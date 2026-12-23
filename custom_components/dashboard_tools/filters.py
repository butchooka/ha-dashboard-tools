"""Find out which entities the filter of an auto-entities card selects.

The card is written in JavaScript. Whoever suggests to delete a rule has to get the same
result in all cases, so this module does everything in the same way as the card.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import math
import operator
import re
from typing import Any

from .neutral import as_list
from .rules import Config
from .snapshot import Entity, Snapshot

# These say how an entity is shown, and not which one.
_NO_CONDITION = {"options", "rename", "sort", "type", "uix_entity_icon_styling"}
# These change all the time.
MOVING = {
    "last_changed",
    "last_triggered",
    "last_updated",
    "state",
    "state_translated",
}
# These attributes never change while Home Assistant is running, or very rarely.
_FIXED_ATTRIBUTES = {
    "attribution",
    "code_format",
    "device_class",
    "editable",
    "effect_list",
    "entity_id",
    "event_types",
    "fan_modes",
    "friendly_name",
    "hvac_modes",
    "icon",
    "max",
    "max_color_temp_kelvin",
    "max_temp",
    "min",
    "min_color_temp_kelvin",
    "min_temp",
    "mode",
    "options",
    "pattern",
    "preset_modes",
    "sound_mode_list",
    "source_list",
    "state_class",
    "step",
    "supported_color_modes",
    "supported_features",
    "swing_modes",
    "target_temp_step",
    "unit_of_measurement",
}
_NUMBER = re.compile(r"\s*([+-]?(?:Infinity|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?))")
_AGO = re.compile(r"([mhd])\s+ago\s*$", re.IGNORECASE)
_MINUTES = {"h": 60, "d": 24 * 60}
_OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "<=": operator.le,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "=": operator.eq,
    "!": operator.ne,
}


class _Missing:
    """A value which does not exist, unlike an empty one."""


_MISSING = _Missing()


class UnsupportedError(Exception):
    """A condition which only the card itself can evaluate."""


@dataclass(slots=True)
class Selection:
    """Entities which a filter card shows."""

    # All entities which can appear, without looking at their states
    possible: list[str] = field(default_factory=list)
    # The ones which appear at the moment
    current: list[str] = field(default_factory=list)
    # Entities for each include and each exclude rule
    includes: list[list[str]] = field(default_factory=list)
    excludes: list[list[str]] = field(default_factory=list)
    # A template adds entities, too
    template: str | None = None


def base_name(key: str) -> str:
    """Return the name of a condition. It can be used twice: "state 1", "state 2"."""
    return key.strip().partition(" ")[0]


def rules_of(config: Config, part: str) -> list[Config]:
    """Return the include or exclude rules of a card."""
    content = config.get("filter")
    rules = content.get(part) if isinstance(content, dict) else None
    return [rule for rule in as_list(rules) if isinstance(rule, dict)]


def conditions(rule: Config) -> dict[str, Any]:
    """Return the conditions of a rule without the options for the card."""
    return {
        key: value for key, value in rule.items() if base_name(key) not in _NO_CONDITION
    }


def filters_of(config: Config, part: str) -> list[Config]:
    """Return the rules which look for entities.

    An include rule with a type is a row for the card, such as a line between two others.
    """
    return [
        rule
        for rule in rules_of(config, part)
        if conditions(rule) and not (part == "include" and "type" in rule)
    ]


def evaluate(config: Config, snapshot: Snapshot) -> Selection:
    """Return the entities of a card. Raise UnsupportedError if nobody can know."""
    result = Selection()
    content = config.get("filter")
    if isinstance(content, dict) and content.get("template"):
        result.template = str(content["template"])
    listed = [
        str(item["entity"]) if isinstance(item, dict) else str(item)
        for item in as_list(config.get("entities"))
        if not isinstance(item, dict) or "entity" in item
    ]
    includes = filters_of(config, "include")
    excludes = filters_of(config, "exclude")
    # A card never shows disabled entities.
    entities = [entity for entity in snapshot.entities.values() if entity.has_state]

    def select(rule: Config, *, moving: bool) -> list[str]:
        return [
            entity.entity_id
            for entity in entities
            if matches(entity, rule, snapshot, moving=moving)
        ]

    result.includes = [select(rule, moving=False) for rule in includes]
    included = list(
        dict.fromkeys([*listed, *(i for ids in result.includes for i in ids)])
    )
    result.excludes = [
        [item for item in select(rule, moving=False) if item in included]
        for rule in excludes
    ]
    # Rules which look at the state only exclude an entity for some time.
    fixed = {
        item
        for rule, found in zip(excludes, result.excludes, strict=True)
        if not is_moving(rule)
        for item in found
    }
    result.possible = [item for item in included if item not in fixed]
    now = {*listed, *(i for rule in includes for i in select(rule, moving=True))}
    now -= {item for rule in excludes for item in select(rule, moving=True)}
    result.current = [item for item in included if item in now]
    return result


def is_moving(rule: Config) -> bool:
    """Return True if the result of a rule changes together with the states."""
    for key, value in conditions(rule).items():
        name = base_name(key)
        if name in MOVING:
            return True
        if name in ("and", "or") and any(is_moving(item) for item in as_list(value)):
            return True
        if name == "not" and isinstance(value, dict) and is_moving(value):
            return True
        if (
            name == "attributes"
            and isinstance(value, dict)
            and not all(map(_is_fixed, value))
        ):
            return True
    return False


def _is_fixed(attribute: str) -> bool:
    """Return True if an attribute does not change."""
    return base_name(attribute).partition(":")[0] in _FIXED_ATTRIBUTES


def matches(
    entity: Entity, rule: Config, snapshot: Snapshot, *, moving: bool = True
) -> bool:
    """Return True if an entity fulfills all conditions of a rule.

    Without moving values, conditions for the state count as fulfilled.
    """
    return all(
        _condition(entity, base_name(key), value, snapshot, moving)
        for key, value in conditions(rule).items()
    )


def _condition(
    entity: Entity, name: str, value: Any, snapshot: Snapshot, moving: bool
) -> bool:
    """Evaluate one condition."""
    if isinstance(value, dict) and "active_choice" in value:
        value = value.get(value["active_choice"])
    if name in MOVING and not moving:
        return True
    if name in ("and", "or"):
        check = all if name == "and" else any
        return check(
            matches(entity, item, snapshot, moving=moving) for item in as_list(value)
        )
    if name == "not":
        if not moving and isinstance(value, dict) and is_moving(value):
            return True
        return not matches(entity, value, snapshot, moving=moving)
    if name == "attributes":
        return all(
            (not moving and not _is_fixed(key))
            or match(pattern, _attribute(entity, base_name(key)))
            for key, pattern in value.items()
        )
    if name == "state":
        return _state(entity, value, snapshot)
    if name == "last_changed":
        return _elapsed(entity, value, snapshot)
    if name in ("group", "group_expanded"):
        members = snapshot.attributes(str(value)).get("entity_id") or ()
        return entity.entity_id in members
    found = _properties(entity, name, snapshot)
    if found is None:
        raise UnsupportedError(name)
    return any(match(value, item) for item in found)


def _properties(entity: Entity, name: str, snapshot: Snapshot) -> list[Any] | None:
    """Return the values of an entity with which a condition is compared."""
    device = snapshot.devices.get(entity.device or "")
    area = snapshot.areas.get(entity.area or "")
    match name:
        case "domain":
            return [entity.domain]
        case "entity_id":
            return [entity.entity_id]
        case "name":
            return [entity.attributes.get("friendly_name", _MISSING)]
        case "area":
            return [area.area_id, area.name] if area else []
        case "floor":
            floor = entity.floor
            return [floor, snapshot.floors.get(floor)] if floor else []
        case "device":
            if device is None:
                return []
            changed = device.name if device.name != device.own_name else None
            return [device.device_id, device.own_name, changed]
        case "device_manufacturer":
            return [device.manufacturer] if device else []
        case "device_model":
            return [device.model] if device else []
        case "integration":
            if not entity.registered:
                return []
            return [entity.integration, entity.config_entry]
        case "label":
            names = [snapshot.labels.get(label) for label in entity.labels]
            return [*entity.labels, *names]
        case "entity_category":
            return [entity.category] if entity.registered else []
        case "hidden_by":
            return [entity.hidden_by] if entity.registered else []
    return None


def _attribute(entity: Entity, name: str) -> Any:
    """Return an attribute, also from inside of another one: "hs_color:1"."""
    value: Any = entity.attributes
    for part in name.split(":"):
        if isinstance(value, Mapping):
            value = value.get(part, _MISSING)
        elif isinstance(value, list | tuple) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else _MISSING
        else:
            return _MISSING
    return value


def _state(
    entity: Entity, value: Any, snapshot: Snapshot, *, ignore_case: bool = False
) -> bool:
    """Evaluate a condition for the state, which can contain several ones."""
    if isinstance(value, list):
        return all(_state(entity, item, snapshot) for item in value)
    if not isinstance(value, dict):
        return match(value, entity.state, ignore_case=ignore_case)
    ignore_case = ignore_case or value.get("ignore_case") is True

    def check(item: Any) -> bool:
        return _state(entity, item, snapshot, ignore_case=ignore_case)

    if isinstance(value.get("and"), list):
        return all(map(check, value["and"]))
    if isinstance(value.get("or"), list):
        return any(map(check, value["or"]))
    if value.get("not") is not None:
        return not check(value["not"])
    target = value.get("value")
    if "entity_id" in value:
        other = snapshot.entities.get(str(value["entity_id"]))
        target = other.state if other else None
    elif "operator" not in value:
        return "value" in value and match(target, entity.state, ignore_case=ignore_case)
    return _compare(
        entity.state, value.get("operator") or "==", target, ignore_case=ignore_case
    )


def _compare(state: str, sign: str, target: Any, *, ignore_case: bool) -> bool:
    """Compare two numbers, or two texts if one of them is no number."""
    if target is None or sign not in _OPERATORS:
        return False
    texts = state.strip(), str(target).strip()
    numbers = _number(texts[0]), _number(texts[1])
    if not any(map(math.isnan, numbers)):
        return _OPERATORS[sign](*numbers)
    if ignore_case:
        texts = texts[0].lower(), texts[1].lower()
    return _OPERATORS[sign](*texts)


def _elapsed(entity: Entity, pattern: Any, snapshot: Snapshot) -> bool:
    """Compare the time since the last change with a number of minutes."""
    if entity.last_changed is None or snapshot.now is None:
        raise UnsupportedError("last_changed")
    elapsed = (snapshot.now - entity.last_changed).total_seconds() / 60
    text = str(pattern)
    if found := _AGO.search(text):
        elapsed /= _MINUTES.get(found[1], 1)
        text = text[: found.start()]
    return _matches_number(text, elapsed)


def match(pattern: Any, value: Any, *, ignore_case: bool = False) -> bool:
    """Compare a value with a pattern."""
    if value is _MISSING:
        return False
    if not isinstance(pattern, str):
        return _is_same(pattern, value)
    if pattern.startswith("$$") or _AGO.search(pattern):
        raise UnsupportedError(pattern)
    if (pattern.startswith("/") and pattern.endswith("/")) or "*" in pattern:
        # The card cuts off the first and the last character, whatever they are.
        text = (
            pattern[1:-1]
            if pattern.startswith("/")
            else f"^{pattern.replace('*', '.*')}$"
        )
        try:
            expression = re.compile(text, re.IGNORECASE if ignore_case else 0)
        except re.error as err:
            raise UnsupportedError(pattern) from err
        return isinstance(value, str) and expression.search(value) is not None
    if _matches_number(pattern, value):
        return True
    if ignore_case and isinstance(value, str):
        return pattern.lower() == value.lower()
    return isinstance(value, str) and pattern == value


def _is_same(first: Any, second: Any) -> bool:
    """Compare two values without any conversion. A list is never the same."""
    if isinstance(first, bool) or isinstance(second, bool):
        return first is second
    if isinstance(first, int | float) and isinstance(second, int | float):
        return first == second
    return first is None and second is None


def _matches_number(pattern: str, value: Any) -> bool:
    """Evaluate a comparison such as "> 5"."""
    for sign, compare in _OPERATORS.items():
        if pattern.startswith(sign):
            # This is true for everything if one of them is no number, like "! on".
            return compare(_number(value), _number(pattern[len(sign) :]))
    return False


def _number(value: Any) -> float:
    """Return the number at the start of a text, as JavaScript does it."""
    if isinstance(value, bool):
        return math.nan
    if isinstance(value, int | float):
        return float(value)
    found = _NUMBER.match(str(value))
    return float(found[1]) if found else math.nan
