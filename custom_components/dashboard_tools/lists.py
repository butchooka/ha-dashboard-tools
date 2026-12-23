"""Cards with fixed entities which show the same as a filter with a short list."""

from copy import deepcopy
from dataclasses import dataclass
import json
import re

from .filters import (
    Selection,
    UnsupportedError,
    base_name,
    conditions,
    filters_of,
    is_moving,
    rules_of,
)
from .neutral import as_list
from .rules import Config
from .snapshot import Snapshot
from .walk import Node

# The new card does the same as these, or it does not need them.
_KNOWN_KEYS = {
    "card",
    "card_param",
    "else",
    "entities",
    "filter",
    "grid_options",
    "layout_options",
    "show_empty",
    "sort",
    "title",
    "type",
    "unique",
    "view_layout",
    "visibility",
}
# Who uses these decides somewhere else which entities belong together.
_GROUPS = {"area", "floor", "group", "group_expanded", "label"}
# Only the filter card itself knows what these do.
_SPECIAL = {"rename", "uix_entity_icon_styling"}
_ALPHABETICAL = {"entity_id", "friendly_name", "name"}

_ABOVE = re.compile(r"^>=?\s*-?[\d.]+\s*$")
# Native conditions do not include the limit itself.
_LIMIT = re.compile(r"^([<>])\s*(-?\d+(?:\.\d+)?)\s*$")
# A comparison, a wildcard, a regular expression, or a template
_NOT_PLAIN = re.compile(r"^[<>=!]|^\$\$|[*/]|\{[{%]")

# These cards show a list with values.
_LISTS = {"entities", "glance"}
_DISTRIBUTION_KEYS = {"color", "icon", "name"}


@dataclass(slots=True)
class _Entry:
    """An entity of the new card."""

    entity: str
    # The options from the filter
    look: Config
    # When it is visible, empty for always
    shown: list[Config]

    def row(self, *, with_conditions: bool = False) -> str | Config:
        """Return the entry for a card with a list of entities."""
        more = {"conditions": self.shown} if with_conditions and self.shown else {}
        if not self.look and not more:
            return self.entity
        return {"entity": self.entity, **self.look, **more}

    def card(self) -> Config:
        """Return a card for this entity alone."""
        result = {"type": self.look["type"], "entity": self.entity, **self.look}
        if self.shown:
            result["visibility"] = [
                *as_list(self.look.get("visibility")),
                *(
                    {"condition": item["condition"], "entity": self.entity, **item}
                    for item in self.shown
                ),
            ]
        return result


def native_list(
    node: Node, selection: Selection, snapshot: Snapshot
) -> tuple[str, list[Config]] | None:
    """Return cards with fixed entities, None if they cannot do the same.

    The first value tells which kind of cards it is.
    """
    config = node.config
    rules = filters_of(config, "include")
    param = config.get("card_param") or "entities"
    inner = config.get("card") or {}
    if (
        param not in ("cards", "entities")
        or not isinstance(inner, dict)
        or param in inner
        or not config.keys() <= _KNOWN_KEYS
        or _is_special(config)
        or (rules and all(_GROUPS & set(map(base_name, rule)) for rule in rules))
    ):
        return None
    inner = {"type": "entities", **deepcopy(inner)}
    names = _in_order(config, selection, snapshot)
    try:
        looks = _looks(config, rules, selection)
        if inner["type"] in _LISTS and (
            card := _distribution(config, rules, names, looks, snapshot)
        ):
            return "distribution", [card]
        shown = _conditions(config, rules, selection)
    except UnsupportedError:
        return None
    if "else" in config and all(shown.values()):
        return None
    entries = [_Entry(name, looks[name], shown[name]) for name in names]
    if param == "cards":
        return _cards(node, inner, entries)
    return _rows(config, inner, entries)


def title_of(config: Config) -> str:
    """Return the title of a card, or of the one inside of it."""
    inner = config.get("card")
    for item in (inner if isinstance(inner, dict) else {}, config):
        for key in ("title", "heading", "name"):
            if isinstance(value := item.get(key), str) and value:
                return value
    return ""


def _distribution(
    config: Config,
    rules: list[Config],
    names: list[str],
    looks: dict[str, Config],
    snapshot: Snapshot,
) -> Config | None:
    """Return a card which compares the values of the largest consumers."""
    states = [_state(rule) for rule in rules]
    classes = {snapshot.attributes(name).get("device_class") for name in names}
    if (
        not states
        or not all(state and _ABOVE.match(state) for state in states)
        or len(classes) != 1
        or not classes <= {"energy", "power"}
        or any(looks[name].keys() - _DISTRIBUTION_KEYS for name in names)
    ):
        return None
    title = {"title": title} if (title := title_of(config)) else {}
    rows = [_Entry(name, looks[name], []).row() for name in names]
    return {"type": "distribution", **title, "entities": rows}


def _rows(
    config: Config, inner: Config, entries: list[_Entry]
) -> tuple[str, list[Config]]:
    """Return one card with a list of entities."""
    first = entries[0].shown
    if not any(entry.shown for entry in entries):
        return "list", [{**inner, "entities": [entry.row() for entry in entries]}]
    card: Config = {"type": "entity-filter"}
    if all(entry.shown == first for entry in entries):
        card["entities"] = [entry.row() for entry in entries]
        card["conditions"] = first
    else:
        card["entities"] = [entry.row(with_conditions=True) for entry in entries]
    card["card"] = inner
    if config.get("show_empty") is False:
        card["show_empty"] = False
    return "threshold", [card]


def _cards(
    node: Node, inner: Config, entries: list[_Entry]
) -> tuple[str, list[Config]] | None:
    """Return one card per entity, arranged like before."""
    moving = any(entry.shown for entry in entries)
    if any("type" not in entry.look for entry in entries) or (
        # The title alone would stay.
        moving and "title" in inner and node.config.get("show_empty") is False
    ):
        return None
    cards = _arranged(node, inner, [entry.card() for entry in entries])
    return "visibility" if moving else "tiles", cards


def _arranged(node: Node, inner: Config, cards: list[Config]) -> list[Config]:
    """Put the cards into the same stack or grid."""
    kind = inner["type"]
    columns = inner.get("columns", 3) if kind == "grid" else None
    if "title" in inner or kind not in ("grid", "horizontal-stack", "vertical-stack"):
        return [{**inner, "cards": cards}]
    if len(cards) == 1 and (kind != "grid" or columns == 1):
        return cards
    if (
        columns in (1, 2)
        and inner.get("square") is False
        and "grid_options" not in node.config
        and len(node.path) > 3
        and node.path[-4] == "sections"
    ):
        # A section is a grid itself, and a tile takes half of its width.
        size: Config = {"grid_options": {"columns": 12}} if columns == 1 else {}
        return [{**card, **size} for card in cards]
    return [{**inner, "cards": cards}]


def _is_special(config: Config) -> bool:
    """Return True if the card does more than to look for entities."""
    rules = rules_of(config, "include")
    for item in (config, *rules):
        sort = item.get("sort")
        if isinstance(sort, list) or (
            isinstance(sort, dict) and sort.keys() & {"count", "divider", "first"}
        ):
            return True
        # A row without an entity is something like a line between two others.
        if "type" in item and item is not config:
            return True
        if item.keys() & _SPECIAL:
            return True
        options = item.get("options") or {}
        if not isinstance(options, dict) or "eval_js" in options:
            return True
    return any(
        isinstance(row, dict) and "entity" not in row
        for row in as_list(config.get("entities"))
    )


def _fixed(config: Config) -> dict[str, Config]:
    """Return the entities which are listed by hand, with their options."""
    result: dict[str, Config] = {}
    for row in as_list(config.get("entities")):
        look = row if isinstance(row, dict) else {"entity": row}
        result.setdefault(
            str(look["entity"]),
            {key: value for key, value in look.items() if key != "entity"},
        )
    return result


def _state(rule: Config) -> str | None:
    """Return the state a rule asks for, None if it does not depend on states."""
    moving = {
        key: value for key, value in conditions(rule).items() if is_moving({key: value})
    }
    if not moving:
        return None
    (key, value), *more = moving.items()
    if more or base_name(key) != "state" or not isinstance(value, str):
        # Native cards cannot check this.
        raise UnsupportedError(key)
    return value


def _condition(rule: Config) -> Config | None:
    """Return the native condition for the state a rule asks for."""
    if (state := _state(rule)) is None:
        return None
    if found := _LIMIT.match(state):
        limit = float(found[2])
        return {
            "condition": "numeric_state",
            "above" if found[1] == ">" else "below": (
                int(limit) if limit.is_integer() else limit
            ),
        }
    if _NOT_PLAIN.search(state):
        raise UnsupportedError("state")
    return {"condition": "state", "state": state}


def _conditions(
    config: Config, rules: list[Config], selection: Selection
) -> dict[str, list[Config]]:
    """Return for each entity when it is visible."""
    wanted: dict[str, list[Config]] = {}
    always = set(_fixed(config))
    for rule, found in zip(rules, selection.includes, strict=True):
        condition = _condition(rule)
        if condition is None:
            always.update(found)
            continue
        for item in found:
            if condition not in wanted.setdefault(item, []):
                wanted[item].append(condition)

    hidden: dict[str, list[str]] = {}
    excludes = filters_of(config, "exclude")
    for rule, found in zip(excludes, selection.excludes, strict=True):
        condition = _condition(rule)
        if condition is None:
            continue
        if "state" not in condition:
            raise UnsupportedError("state")
        for item in found:
            hidden.setdefault(item, []).append(condition["state"])

    return {
        item: _combined(
            [] if item in always else wanted.get(item, []),
            list(dict.fromkeys(hidden.get(item, []))),
        )
        for item in selection.possible
    }


def _combined(wanted: list[Config], hidden: list[str]) -> list[Config]:
    """Return the conditions of an entity without the needless ones."""
    if any("state" in condition for condition in wanted):
        if any("state" not in condition for condition in wanted):
            raise UnsupportedError("state")
        states = [item["state"] for item in wanted if item["state"] not in hidden]
        if not states:
            raise UnsupportedError("state")
        return [{"condition": "state", "state": _one(states)}]
    if len(wanted) > 1:
        raise UnsupportedError("state")
    if wanted:
        # A text such as "unavailable" is never above or below a number.
        hidden = [item for item in hidden if _is_number(item)]
    if not hidden:
        return wanted
    return [*wanted, {"condition": "state", "state_not": _one(hidden)}]


def _one(values: list[str]) -> str | list[str]:
    """Return a single value if there is only one."""
    return values[0] if len(values) == 1 else values


def _is_number(value: str) -> bool:
    """Return True if a state is a number."""
    try:
        float(value)
    except ValueError:
        return False
    return True


def _looks(
    config: Config, rules: list[Config], selection: Selection
) -> dict[str, Config]:
    """Return the options for each entity."""
    listed = _fixed(config)
    result = dict(listed)
    for rule, found in zip(rules, selection.includes, strict=True):
        text = json.dumps(rule.get("options") or {})
        for item in found:
            # The filter card replaces this text everywhere.
            look = json.loads(text.replace("this.entity_id", item))
            if result.setdefault(item, look) != look and item not in listed:
                # The look depends on the state, or the entity is there twice.
                raise UnsupportedError("options")
    return result


def _in_order(config: Config, selection: Selection, snapshot: Snapshot) -> list[str]:
    """Sort the entities, as far as the order does not depend on their states."""
    sort = config.get("sort")
    sort = sort if isinstance(sort, dict) else {}
    method = sort.get("method")

    def name(item: str) -> list[tuple[int, str]]:
        return _natural(item if method == "entity_id" else snapshot.name(item))

    if method:
        return sorted(
            selection.possible,
            key=name,
            reverse=method in _ALPHABETICAL and bool(sort.get("reverse")),
        )
    # Without this, the order of the rules counts.
    groups = [list(_fixed(config)), *(sorted(i, key=name) for i in selection.includes)]
    order = dict.fromkeys(item for group in groups for item in group)
    return [item for item in order if item in selection.possible]


def _natural(name: str) -> list[tuple[int, str]]:
    """Return a key which sorts "Plug 10" after "Plug 9"."""
    return [
        (int(part), "") if part.isdigit() else (-1, part.lower())
        for part in re.split(r"(\d+)", name)
        if part
    ]
