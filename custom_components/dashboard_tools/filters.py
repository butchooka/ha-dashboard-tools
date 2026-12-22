"""Find out which entities the filter of an auto-entities card selects."""

from collections.abc import Mapping
from dataclasses import dataclass, field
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
_COMPARISON = re.compile(r"^(<=|>=|==|!=|<|>|=|!)\s*(-?[\d.]+)")
_AGO = re.compile(r"\s*([mhd])\s+ago\s*$", re.IGNORECASE)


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
    return key.partition(" ")[0]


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
    includes = [rule for rule in rules_of(config, "include") if conditions(rule)]
    excludes = [rule for rule in rules_of(config, "exclude") if conditions(rule)]
    entities = list(snapshot.entities.values())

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
        if name == "attributes" and any(_compares(item) for item in value.values()):
            return True
    return False


def _compares(pattern: Any) -> bool:
    """Return True for a comparison with a number."""
    return isinstance(pattern, str) and _COMPARISON.match(pattern) is not None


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
            (not moving and _compares(pattern))
            or match(pattern, _attribute(entity, base_name(key)))
            for key, pattern in value.items()
        )
    if name == "state":
        return _state(entity, value, snapshot)
    if name in ("last_changed", "last_updated"):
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
            return [entity.name]
        case "area":
            return [area.area_id, area.name] if area else []
        case "floor":
            return [entity.floor, snapshot.floors.get(entity.floor or "")]
        case "device":
            return [device.device_id, device.name] if device else []
        case "device_manufacturer":
            return [device.manufacturer] if device else []
        case "device_model":
            return [device.model] if device else []
        case "integration":
            return [entity.integration]
        case "label":
            names = [snapshot.labels.get(label) for label in entity.labels]
            return [*entity.labels, *names]
        case "entity_category":
            return [entity.category]
        case "hidden_by":
            return [entity.hidden_by]
    return None


def _attribute(entity: Entity, name: str) -> Any:
    """Return an attribute, also from inside of another one: "hs_color:1"."""
    value: Any = entity.attributes
    for part in name.split(":"):
        if isinstance(value, Mapping):
            value = value.get(part)
        elif isinstance(value, list | tuple) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else None
        else:
            return None
    return value


def _state(entity: Entity, value: Any, snapshot: Snapshot) -> bool:
    """Evaluate a condition for the state, which can contain several ones."""
    if isinstance(value, list):
        return all(_state(entity, item, snapshot) for item in value)
    if not isinstance(value, dict):
        return match(value, entity.state)
    if "and" in value:
        return all(_state(entity, item, snapshot) for item in value["and"])
    if "or" in value:
        return any(_state(entity, item, snapshot) for item in value["or"])
    if "not" in value:
        return not _state(entity, value["not"], snapshot)
    target = value.get("value")
    if "entity_id" in value:
        other = snapshot.entities.get(value["entity_id"])
        target = other.state if other else None
    if value.get("operator"):
        return match(f"{value['operator']} {target}", entity.state)
    if value.get("ignore_case"):
        return match(str(target).lower(), entity.state.lower())
    return match(target, entity.state)


def _elapsed(entity: Entity, pattern: Any, snapshot: Snapshot) -> bool:
    """Compare the time since the last change with a number of minutes."""
    if entity.last_changed is None or snapshot.now is None:
        raise UnsupportedError("last_changed")
    minutes = (snapshot.now - entity.last_changed).total_seconds() / 60
    text = str(pattern)
    if found := _AGO.search(text):
        minutes /= {"m": 1, "h": 60, "d": 1440}[found[1].lower()]
        text = text[: found.start()]
    return match(text, minutes)


def match(pattern: Any, value: Any) -> bool:
    """Compare a value with a pattern in the same way as the card does."""
    if (value is None and pattern is not None) or isinstance(pattern, list | dict):
        # The card does not look into lists.
        return False
    if not isinstance(pattern, str):
        return bool(pattern == value)
    if pattern.startswith("$$"):
        raise UnsupportedError("$$")
    if len(pattern) > 1 and pattern.startswith("/") and pattern.endswith("/"):
        try:
            return re.search(pattern[1:-1], str(value)) is not None
        except re.error as err:
            raise UnsupportedError(pattern) from err
    if "*" in pattern:
        # The card treats everything else like a regular expression, too.
        try:
            return re.fullmatch(pattern.replace("*", ".*"), str(value)) is not None
        except re.error as err:
            raise UnsupportedError(pattern) from err
    if found := _COMPARISON.match(pattern):
        try:
            number, limit = float(value), float(found[2])
        except TypeError, ValueError:
            return pattern == value
        return {
            "<=": number <= limit,
            ">=": number >= limit,
            "<": number < limit,
            ">": number > limit,
            "!=": number != limit,
            "!": number != limit,
            "==": number == limit,
            "=": number == limit,
        }[found[1]]
    return pattern == value
