"""Look for problems in a dashboard. Nothing here changes it."""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
from typing import Any

from homeassistant.util import slugify

from .const import Certainty, Effort, Group
from .decisions import Place
from .filters import (
    Selection,
    UnsupportedError,
    base_name,
    conditions,
    evaluate,
    is_moving,
    rules_of,
)
from .findings import CLEANUP, Change, Finding, remove_card, without
from .neutral import as_list, is_template
from .rules import CardRule, Config, Deprecation, Rules, is_since
from .snapshot import Entity, Resource, Snapshot
from .walk import Node, Path, checksum, entity_ids, strings, walk

FILTER = "custom:auto-entities"
_FLOORPLAN = "custom:floorplan-card"

# Up to this number of entities, a list by hand is clearer than a filter.
_SHORT_LIST = 15
# A device with less entities fits onto a dashboard.
_MANY_OF_A_DEVICE = 10
_MANY_FILTERS = 3
# A template which watches more entities than this is worth a look.
_MANY_ENTITIES = 50
_LONG_HISTORY = 72
_LARGE_FILE = 500_000
# Two cards with this share of common entities show the same.
_SAME_CARD = 0.8
_SAME_CARD_ENTITIES = 5
# For these, the color of a tile depends on the state.
_STATE_COLORS = {
    "alarm_control_panel",
    "binary_sensor",
    "climate",
    "cover",
    "fan",
    "input_boolean",
    "light",
    "lock",
    "media_player",
    "person",
    "switch",
    "vacuum",
    "valve",
}
_CONTROLLED = {"climate", "cover", "light", "media_player", "switch"}
_COMPARED_STATE = re.compile(r"state\s*===?\s*[\"'](\w+)[\"']")
_NUMBER = re.compile(r"^\s*>=?\s*(-?[\d.]+)\s*$")
_LANDSCAPE = re.compile(r"landscape|quer|horizontal|desktop|wide", re.IGNORECASE)
_PORTRAIT = re.compile(r"portrait|hoch|vertical|mobile|phone|handy", re.IGNORECASE)
# Texts and spaces can be there twice.
_NO_DUPLICATE = {"heading", "markdown", "custom:mushroom-empty-card", "custom:gap-card"}


@dataclass(frozen=True, slots=True)
class TemplateUse:
    """What causes a template to be calculated again."""

    entities: frozenset[str] = frozenset()
    time: bool = False
    # Result of the template of a filter
    result: tuple[str, ...] = ()


@dataclass(slots=True)
class Checker:
    """All checks for a dashboard."""

    config: Config
    snapshot: Snapshot
    rules: Rules
    templates: Mapping[str, TemplateUse] = field(default_factory=dict)
    _nodes: list[Node] = field(init=False)
    _selections: dict[Path, Selection] = field(init=False)

    def __post_init__(self) -> None:
        """Prepare what several checks need."""
        self._nodes = list(walk(self.config))
        self._selections = {}
        for node in self._nodes:
            if node.type != FILTER:
                continue
            try:
                self._selections[node.path] = evaluate(node.config, self.snapshot)
            except UnsupportedError:
                continue

    def run(self) -> list[Finding]:
        """Return all findings, the most important ones first."""
        checks: tuple[Callable[[], Iterator[Finding]], ...] = (
            self._empty_filters,
            self._state_words,
            self._unknown_keys,
            self._missing_entities,
            self._cards_at_once,
            self._hidden_unavailable,
            self._same_names,
            self._offline,
            self._deprecated,
            self._successors,
            self._announcements,
            self._masonry,
            self._templates,
            self._history,
            self._many_filters,
            self._resources,
            self._merged_filters,
            self._device_filters,
            self._fixed_filters,
            self._useless_excludes,
            self._duplicates,
            self._single_use,
            self._fixed_colors,
            self._defaults,
            self._empty_values,
            self._same_as_entity,
            self._paths,
        )
        found = [finding for check in checks for finding in check()]
        order = list(Group)
        return sorted(found, key=lambda finding: order.index(finding.group))

    # Errors

    def _empty_filters(self) -> Iterator[Finding]:
        """Find filters which can never show anything."""
        for node, selection in self._filters():
            rules = [
                rule for rule in rules_of(node.config, "include") if conditions(rule)
            ]
            if selection.template or not rules:
                continue
            if not selection.possible:
                other = node.config.get("else")
                yield Finding(
                    "filter_empty",
                    Group.ERROR,
                    Certainty.CERTAIN,
                    Effort.NONE,
                    [Place.of(node)],
                    {"filter": _describe(rules[0])},
                    edits=[(node.path, _replace(other) if other else remove_card)],
                    decision=f"filter_empty_{checksum(node.config)[:8]}",
                    before=[node.config],
                    after=[other] if other else [],
                )
                continue
            empty = [
                rule
                for rule, found in zip(rules, selection.includes, strict=True)
                if not found
            ]
            if empty:
                yield Finding(
                    "filter_rule_empty",
                    Group.ERROR,
                    Certainty.LIKELY,
                    Effort.NONE,
                    [Place.of(node)],
                    {"filter": ", ".join(map(_describe, empty))},
                    edits=[(node.path, _without_rules("include", empty))],
                    decision=CLEANUP,
                )

    def _state_words(self) -> Iterator[Finding]:
        """Find translated words where the technical state is needed."""
        for node in self._nodes:
            if node.type != FILTER:
                continue
            words = {
                word
                for part in ("include", "exclude")
                for rule in rules_of(node.config, part)
                for word in self._words(rule)
            }
            if words:
                states = {word: self.rules.state_words[word] for word in words}
                yield Finding(
                    "state_word",
                    Group.ERROR,
                    Certainty.CERTAIN,
                    Effort.NONE,
                    [Place.of(node)],
                    {
                        "word": ", ".join(sorted(words)),
                        "state": ", ".join(sorted(set(states.values()))),
                    },
                    edits=[(node.path, _translate_states(states))],
                    decision=CLEANUP,
                )

    def _words(self, rule: Config) -> Iterator[str]:
        """Yield all states of a rule which no entity can have."""
        for key, value in rule.items():
            if base_name(key) in ("and", "or", "not"):
                for inner in as_list(value):
                    if isinstance(inner, dict):
                        yield from self._words(inner)
            elif base_name(key) == "state":
                for word in as_list(value):
                    if word in self.rules.state_words and not any(
                        entity.state == word
                        for entity in self.snapshot.entities.values()
                    ):
                        yield word

    def _unknown_keys(self) -> Iterator[Finding]:
        """Find keys which a card does not know."""
        found: dict[tuple[str, str], list[Node]] = {}
        for node in self._nodes:
            rule = self._rule(node)
            if rule is None or rule.keys is None or not self._is_covered(rule):
                continue
            allowed = {
                *rule.keys,
                *rule.match,
                *self.rules.common_keys,
                *self.rules.extension_keys,
            }
            for key in node.config:
                if key not in allowed and not key.startswith("_"):
                    found.setdefault((node.type, key), []).append(node)
        for (card, key), nodes in found.items():
            yield Finding(
                "unknown_key",
                Group.ERROR,
                Certainty.LIKELY,
                Effort.NONE,
                [Place.of(node) for node in nodes],
                {"key": key, "card": card},
                edits=[(node.path, without(key)) for node in nodes],
                decision=CLEANUP,
            )

    def _missing_entities(self) -> Iterator[Finding]:
        """Find entities which do not exist."""
        known = frozenset(self.snapshot.entities)
        if not known:
            return
        found: dict[str, list[Node]] = {}
        for node in self._nodes:
            content = _own(node.config)
            if node.type == FILTER:
                # There is another check for filters without a match.
                content.pop("filter", None)
            for entity in entity_ids(content, known) - known:
                found.setdefault(entity, []).append(node)
        for entity, nodes in sorted(found.items()):
            single = [node for node in nodes if node.config.get("entity") == entity]
            lists = [node for node in nodes if _in_list(node.config, entity)]
            edits: list[tuple[Path, Change]] = [
                *((node.path, remove_card) for node in single),
                *((node.path, _without_entity(entity)) for node in lists),
            ]
            first = (*single, *lists)[:1]
            yield Finding(
                "entity_missing",
                Group.ERROR,
                Certainty.LIKELY,
                Effort.NONE if edits else Effort.LOW,
                [Place.of(node) for node in nodes],
                {"entity": entity},
                edits=edits,
                decision=f"entity_missing_{slugify(entity)}" if edits else None,
                before=[node.config for node in first],
                after=[
                    new
                    for node in lists[: 0 if single else 1]
                    for new in _without_entity(entity)(node.config)
                ],
            )

    def _cards_at_once(self) -> Iterator[Finding]:
        """Find two cards with the same content which are both visible."""
        for first, second in self._similar_cards():
            before = [first.config, second.config]
            landscape, portrait = _orientation(first, second)
            after = [
                _only_for(first.config, landscape),
                _only_for(second.config, portrait),
            ]
            yield Finding(
                "cards_at_once",
                Group.ERROR,
                Certainty.LIKELY,
                Effort.NONE,
                [Place.of(first), Place.of(second)],
                {"card": first.type, "count": str(len(_entities(first)))},
                edits=[
                    (first.path, _show_only_for(landscape)),
                    (second.path, _show_only_for(portrait)),
                ],
                decision=f"cards_at_once_{checksum(before)[:8]}",
                before=before,
                after=after,
            )
            different = [
                f"{element} ({one} / {other})"
                for element, one, other in _differences(first.config, second.config)
            ]
            if different:
                yield Finding(
                    "mapping_differs",
                    Group.ERROR,
                    Certainty.CERTAIN,
                    Effort.LOW,
                    [Place.of(first), Place.of(second)],
                    {"elements": ", ".join(different)},
                )

    def _similar_cards(self) -> Iterator[tuple[Node, Node]]:
        """Yield pairs of cards in the same view with nearly the same entities."""
        candidates = [
            node
            for node in self._nodes
            if node.type.startswith("custom:")
            and node.type != FILTER
            and not _has_condition(node)
            and len(_entities(node)) >= _SAME_CARD_ENTITIES
            and (rule := self._rule(node)) is not None
            and rule.kind != "container"
        ]
        for index, first in enumerate(candidates):
            for second in candidates[index + 1 :]:
                if (first.view, first.type) != (second.view, second.type):
                    continue
                one, other = _entities(first), _entities(second)
                if len(one & other) >= _SAME_CARD * len(one | other):
                    yield first, second

    def _hidden_unavailable(self) -> Iterator[Finding]:
        """Find entities without a value which look like they had one."""
        for node in self._nodes:
            rule = self._rule(node)
            if rule is None or not rule.state_templates:
                continue
            found = {
                entity: states
                for part, states in _state_rules(node.config)
                for entity in part
                if (known := self.snapshot.entities.get(entity)) and not known.available
            }
            if found:
                yield Finding(
                    "unavailable_hidden",
                    Group.ERROR,
                    Certainty.CERTAIN,
                    Effort.LOW,
                    [Place.of(node)],
                    {
                        "entities": ", ".join(map(self.snapshot.name, sorted(found))),
                        "states": ", ".join(
                            sorted({s for v in found.values() for s in v})
                        ),
                    },
                )

    def _same_names(self) -> Iterator[Finding]:
        """Find different entities which look the same to the user."""
        groups: dict[tuple[str, frozenset[str]], dict[str, list[Node]]] = {}
        for node in self._nodes:
            for entity_id in _entities(node, own=True):
                entity = self.snapshot.entities.get(entity_id)
                if entity is None or entity.domain not in _CONTROLLED:
                    continue
                words = frozenset(re.findall(r"\w+", entity.name.lower()))
                if words:
                    users = groups.setdefault((entity.domain, words), {})
                    users.setdefault(entity_id, []).append(node)
        for users in groups.values():
            if len(users) < 2:
                continue
            first, second, *_ = sorted(users)
            if any(node in users[second] for node in users[first]):
                # Next to each other, that is probably intended.
                continue
            yield Finding(
                "same_name",
                Group.ERROR,
                Certainty.POSSIBLE,
                Effort.LOW,
                [Place.of(users[first][0]), Place.of(users[second][0])],
                {
                    "name": self.snapshot.name(first),
                    "first": first,
                    "second": second,
                },
            )

    def _offline(self) -> Iterator[Finding]:
        """Find devices which do not report anything."""
        used = {entity for node in self._nodes for entity in _entities(node, own=True)}
        for selection in self._selections.values():
            used |= set(selection.current)
        devices: dict[str, list[Entity]] = {}
        for entity_id in used:
            entity = self.snapshot.entities.get(entity_id)
            if entity is not None:
                devices.setdefault(entity.device or entity_id, []).append(entity)
        offline = {
            self._device_name(key, entities): len(entities)
            for key, entities in devices.items()
            if all(entity.state == "unavailable" for entity in entities)
        }
        if offline:
            names = [f"{name} ({count})" for name, count in sorted(offline.items())]
            yield Finding(
                "device_offline",
                Group.ERROR,
                Certainty.POSSIBLE,
                Effort.LOW,
                [],
                {"devices": ", ".join(names), "count": str(sum(offline.values()))},
            )

    def _device_name(self, key: str, entities: list[Entity]) -> str:
        """Return the name of a device, or of an entity without a device."""
        device = self.snapshot.devices.get(key)
        return device.name if device else self.snapshot.name(entities[0].entity_id)

    # Future

    def _deprecated(self) -> Iterator[Finding]:
        """Find keys which will be replaced."""
        version = self.snapshot.home_assistant
        # Usually several keys of the same card at once
        later: dict[tuple[str, str], list[tuple[Deprecation, Node]]] = {}
        for item in self.rules.all_deprecated:
            nodes = [node for node in self._nodes if self._uses(node, item)]
            if not nodes:
                continue
            if item.since and not is_since(version, item.since):
                group = later.setdefault((item.since, item.source), [])
                group.extend((item, node) for node in nodes)
                continue
            change = _migration(item)
            yield Finding(
                "deprecated",
                Group.FUTURE,
                Certainty.CERTAIN,
                Effort.NONE,
                [Place.of(node) for node in nodes],
                {
                    "key": item.key,
                    "use": item.use,
                    "count": str(sum(_count_key(node, item) for node in nodes)),
                },
                source=item.source,
                edits=[(node.path, change) for node in nodes],
                decision=CLEANUP,
            )
        for (since, source), found in later.items():
            places = {node.path: Place.of(node) for _, node in found}
            yield Finding(
                "deprecated_later",
                Group.FUTURE,
                Certainty.CERTAIN,
                Effort.LOW,
                list(places.values()),
                {
                    "key": ", ".join(sorted({item.key for item, _ in found})),
                    "use": ", ".join(sorted({item.use for item, _ in found})),
                    "version": since,
                    "count": str(len(found)),
                },
                source=source,
            )

    def _uses(self, node: Node, item: Deprecation) -> bool:
        """Return True if a card uses a deprecated key."""
        if item.actions:
            rule = self._rule(node)
            if rule is None or rule.family not in ("native", "mushroom"):
                # Other cards have their own actions.
                return False
            return any(item.key in action for _, action in _actions(node.config))
        types = item.badges if node.is_badge else item.cards
        if node.type not in types and ("*" not in types or node.is_badge):
            return False
        if item.nested:
            return _count_key(node, item) > 0
        return item.key in node.config

    def _successors(self) -> Iterator[Finding]:
        """Find cards whose project has ended, or continues at another place."""
        for card, rule in self.rules.cards.items():
            nodes = [node for node in self._nodes if node.type == card]
            if not nodes or not rule.repository:
                continue
            if rule.archived and not rule.successor:
                yield Finding(
                    "orphaned",
                    Group.FUTURE,
                    Certainty.CERTAIN,
                    Effort.LOW,
                    [Place.of(node) for node in nodes],
                    {"card": card, "repository": rule.repository},
                    source=f"https://github.com/{rule.repository}",
                )
            if not rule.successor:
                continue
            new = rule.successor["repository"]
            if new.lower() in self.snapshot.versions:
                continue
            installed = rule.repository.lower() in self.snapshot.versions
            yield Finding(
                "successor",
                Group.FUTURE,
                Certainty.CERTAIN if installed else Certainty.LIKELY,
                Effort.LOW,
                [Place.of(node) for node in nodes],
                {
                    "card": card,
                    "old": rule.repository,
                    "new": new,
                    "date": rule.successor["last_change"],
                },
                source=rule.successor["source"],
            )

    def _announcements(self) -> Iterator[Finding]:
        """Mention changes of the next version which affect this dashboard."""
        cards = Counter(
            node.type for node in self._nodes if node.type.startswith("custom:")
        )
        for item in self.rules.families["native"].announcements:
            if cards and not is_since(self.snapshot.home_assistant, item["since"]):
                yield Finding(
                    item["key"],
                    Group.FUTURE,
                    Certainty.POSSIBLE,
                    Effort.LOW,
                    [],
                    {"cards": ", ".join(sorted(cards)), "version": item["since"]},
                    source=item["source"],
                )

    def _masonry(self) -> Iterator[Finding]:
        """Find views with the old layout."""
        views = [
            (index, view)
            for index, view in enumerate(self.config.get("views", ()))
            if isinstance(view, dict)
            and view.get("type", "masonry") == "masonry"
            and not view.get("panel")
            and view.get("cards")
            and "strategy" not in view
        ]
        if views:
            yield Finding(
                "masonry",
                Group.FUTURE,
                Certainty.POSSIBLE,
                Effort.NONE,
                [
                    Place(str(view.get("title") or index + 1), "view")
                    for index, view in views
                ],
                {"count": str(len(views))},
                edits=[(("views", index), to_sections) for index, _ in views],
                decision="masonry",
            )

    # Load

    def _templates(self) -> Iterator[Finding]:
        """Find templates which are calculated very often."""
        for node in self._nodes:
            for path, text in strings(_own(node.config)):
                use = self.templates.get(text)
                if use is None or len(use.entities) <= _MANY_ENTITIES:
                    continue
                rate = self.snapshot.rate(use.entities) + use.time
                yield Finding(
                    "template_load_time" if use.time else "template_load",
                    Group.LOAD,
                    Certainty.CERTAIN if self.snapshot.changes else Certainty.LIKELY,
                    Effort.LOW,
                    [Place.of(node)],
                    {
                        "key": str(path[-1]) if path else "",
                        "count": str(len(use.entities)),
                        "rate": f"{rate:.0f}",
                    },
                )

    def _history(self) -> Iterator[Finding]:
        """Find charts which load a long history."""
        for node in self._nodes:
            rule = self._rule(node)
            hours = node.config.get("hours_to_show")
            if not isinstance(hours, int | float) or hours < _LONG_HISTORY:
                continue
            if node.type != "history-graph" and (rule is None or not rule.history):
                continue
            entities = sorted(_entities(node, own=True))
            statistics = entities and all(
                self.snapshot.attributes(entity).get("state_class")
                for entity in entities
            )
            new = None
            if node.type == "history-graph" and statistics:
                new = _statistics_graph(node.config, hours)
            yield Finding(
                "history_long",
                Group.LOAD,
                Certainty.CERTAIN,
                Effort.NONE if new else Effort.LOW,
                [Place.of(node)],
                {"hours": f"{hours:g}", "count": str(len(entities))},
                edits=[(node.path, _use_statistics(hours))] if new else [],
                decision=f"history_long_{checksum(node.config)[:8]}" if new else None,
                before=[node.config],
                after=[new] if new else [],
            )

    def _many_filters(self) -> Iterator[Finding]:
        """Find views in which many cards look at all entities."""
        views = Counter(node.view_title for node in self._nodes if node.type == FILTER)
        many = {view: count for view, count in views.items() if count >= _MANY_FILTERS}
        if many:
            rate = sum((self.snapshot.changes or {}).values())
            yield Finding(
                "filter_load",
                Group.LOAD,
                Certainty.CERTAIN if self.snapshot.changes else Certainty.LIKELY,
                Effort.LOW,
                [Place(view, FILTER, str(count)) for view, count in many.items()],
                {
                    "count": str(sum(views.values())),
                    "entities": str(len(self.snapshot.entities)),
                    "rate": f"{rate:.0f}",
                },
            )

    def _resources(self) -> Iterator[Finding]:
        """Find additional files which are not needed, or very large."""
        used = {item.removeprefix("custom:") for item in self.snapshot.used_types}
        names: dict[str, Resource] = {}
        for resource in self.snapshot.resources:
            if resource.name in names and resource.name:
                yield self._resource("resource_twice", resource, Certainty.CERTAIN)
                continue
            names[resource.name] = resource
            if self._is_used(resource, used) is False:
                known = resource.elements is not None
                yield self._resource(
                    "resource_unused"
                    if resource.from_marketplace or resource.url.startswith("/local/")
                    else "resource_unused_integration",
                    resource,
                    Certainty.LIKELY if known else Certainty.POSSIBLE,
                )
            elif (resource.size or 0) > _LARGE_FILE:
                yield self._resource("resource_large", resource, Certainty.CERTAIN)

    def _resource(self, key: str, resource: Resource, certainty: Certainty) -> Finding:
        """Return a finding for a file."""
        size = f"{resource.size / 1000:.0f}" if resource.size else "?"
        return Finding(
            key,
            Group.LOAD,
            certainty,
            Effort.LOW,
            [],
            {"file": resource.url.partition("?")[0], "size": size},
        )

    def _is_used(self, resource: Resource, used: set[str]) -> bool | None:
        """Return if any dashboard uses a file, None if nobody can know."""
        for name, keys in self.rules.extensions.items():
            if name in (resource.name.lower(), resource.folder.lower()):
                return any(key in self.snapshot.used_keys for key in keys) or None
        if resource.elements is not None:
            if not resource.elements:
                return None
            return any(
                element == item or element.startswith(f"{item}-") or item in element
                for element in resource.elements
                for item in used
            )
        name = resource.name.lower().removesuffix(".min")
        words = [word for word in re.split(r"[^a-z0-9]+", name) if len(word) > 3]
        generic = {"card", "cards", "lovelace", "bundle", "main", "index"}
        words = [word for word in words if word not in generic]
        if not words:
            return None
        return any(word in item for word in words for item in used)

    # Simplifications

    def _merged_filters(self) -> Iterator[Finding]:
        """Find filters which only differ in the state."""
        for nodes in self._state_filters():
            first = nodes[0]
            merge = _merge_filters([_state_of(node.config) for node in nodes])
            yield Finding(
                "filter_merge",
                Group.SIMPLIFY,
                Certainty.CERTAIN,
                Effort.NONE,
                [Place.of(node) for node in nodes],
                {"count": str(len(self._selections[first.path].possible))},
                edits=[
                    (first.path, merge),
                    *((node.path, remove_card) for node in nodes[1:]),
                ],
                decision=f"filter_merge_{checksum(first.config)[:8]}",
                before=[node.config for node in nodes],
                after=merge(first.config),
            )

    def _state_filters(self) -> list[list[Node]]:
        """Return filters next to each other with the same entities."""
        groups: dict[tuple[Any, ...], list[Node]] = {}
        for node, selection in self._filters():
            by_state = any(map(is_moving, rules_of(node.config, "include")))
            if by_state and selection.possible and not selection.template:
                key = (node.path[:-1], frozenset(selection.possible))
                groups.setdefault(key, []).append(node)
        return [nodes for nodes in groups.values() if len(nodes) > 1]

    def _device_filters(self) -> Iterator[Finding]:
        """Find filters which list a complete device."""
        for node, selection in self._filters():
            devices = {
                entity.device
                for item in selection.possible
                if (entity := self.snapshot.entities.get(item))
            }
            if (
                len(selection.possible) < _MANY_OF_A_DEVICE
                or len(devices) != 1
                or not (device_id := devices.pop())
                or node.path in self._merged_paths()
            ):
                continue
            name = self._device_name(device_id, [])
            link = {
                "type": "shortcut",
                "label": _title(node.config) or name,
                "icon": "mdi:devices",
                "tap_action": {
                    "action": "navigate",
                    "navigation_path": f"/config/devices/device/{device_id}",
                },
            }
            yield Finding(
                "filter_device",
                Group.SIMPLIFY,
                Certainty.CERTAIN,
                Effort.NONE,
                [Place.of(node)],
                {"device": name, "count": str(len(selection.possible))},
                edits=[(node.path, _replace(link))],
                decision=f"filter_device_{checksum(node.config)[:8]}",
                before=[node.config],
                after=[link],
            )

    def _merged_paths(self) -> set[Path]:
        """Return the filters for which there is a better suggestion."""
        return {node.path for nodes in self._state_filters() for node in nodes}

    def _fixed_filters(self) -> Iterator[Finding]:
        """Find filters with a short list of entities."""
        merged = self._merged_paths()
        for node, selection in self._filters():
            count = len(selection.possible)
            devices = {
                self.snapshot.entities[item].device
                for item in selection.possible
                if item in self.snapshot.entities
            }
            if (
                selection.template
                or not 0 < count <= _SHORT_LIST
                or node.path in merged
                or (
                    count >= _MANY_OF_A_DEVICE
                    and len(devices) == 1
                    and None not in devices
                )
            ):
                continue
            native = _native_list(node, selection.possible, self.snapshot)
            if native is None:
                continue
            kind, cards = native
            yield Finding(
                f"filter_fixed_{kind}",
                Group.SIMPLIFY,
                Certainty.CERTAIN,
                Effort.NONE,
                [Place.of(node)],
                {"count": str(count)},
                edits=[(node.path, _replace(*cards))],
                decision=f"filter_fixed_{checksum(node.config)[:8]}",
                before=[node.config],
                after=cards,
            )

    def _useless_excludes(self) -> Iterator[Finding]:
        """Find exclude rules without any effect."""
        for node, selection in self._filters():
            rules = [
                rule for rule in rules_of(node.config, "exclude") if conditions(rule)
            ]
            if selection.template or not selection.possible:
                continue
            useless = [
                rule
                for rule, found in zip(rules, selection.excludes, strict=True)
                if not found and not is_moving(rule)
            ]
            if useless:
                yield Finding(
                    "exclude_useless",
                    Group.SIMPLIFY,
                    Certainty.CERTAIN,
                    Effort.NONE,
                    [Place.of(node)],
                    {"count": str(len(useless)), "total": str(len(rules))},
                    edits=[(node.path, _without_rules("exclude", useless))],
                    decision=CLEANUP,
                )

    def _duplicates(self) -> Iterator[Finding]:
        """Find cards which exist twice in a view."""
        known: dict[tuple[int, str], Node] = {}
        for node in self._nodes:
            if node.is_badge or node.parents or node.type in _NO_DUPLICATE:
                continue
            first = known.setdefault((node.view, checksum(node.config)), node)
            if first is not node:
                yield Finding(
                    "duplicate_card",
                    Group.SIMPLIFY,
                    Certainty.CERTAIN,
                    Effort.NONE,
                    [Place.of(node)],
                    {"card": node.type},
                    edits=[(node.path, remove_card)],
                    decision=f"duplicate_card_{checksum(node.config)[:8]}",
                    before=[node.config, node.config],
                    after=[node.config],
                )

    def _single_use(self) -> Iterator[Finding]:
        """Find custom cards which are used only once."""
        for node in self._nodes:
            if not node.type.startswith("custom:"):
                continue
            if self.snapshot.used_types.get(node.type) != 1:
                continue
            rule = self._rule(node)
            element = node.type.removeprefix("custom:")
            own = [
                item
                for item in self.snapshot.resources
                if element in (item.elements or ()) or item.name in element
            ]
            shipped = own and not any(
                item.from_marketplace or item.url.startswith("/local/") for item in own
            )
            native = rule.native if rule else None
            key = "single_use"
            if shipped:
                key = "single_use_integration"
            elif native:
                key = "single_use_native"
            yield Finding(
                key,
                Group.SIMPLIFY,
                Certainty.LIKELY,
                Effort.LOW,
                [Place.of(node)],
                {"card": node.type, "native": native or ""},
            )

    def _fixed_colors(self) -> Iterator[Finding]:
        """Find colors which hide the state."""
        nodes = [
            node
            for node in self._nodes
            if node.type in ("tile", "button")
            and node.config.get("color") not in (None, "", "state")
            and str(node.config.get("entity")).partition(".")[0] in _STATE_COLORS
        ]
        if nodes:
            change = without("color")
            yield Finding(
                "fixed_color",
                Group.SIMPLIFY,
                Certainty.POSSIBLE,
                Effort.NONE,
                [Place.of(node) for node in nodes],
                {"count": str(len(nodes))},
                edits=[(node.path, change) for node in nodes],
                decision="fixed_color",
                before=[nodes[0].config],
                after=change(nodes[0].config),
            )

    def _defaults(self) -> Iterator[Finding]:
        """Find values which are the same as without the key."""
        found = {}
        for node in self._nodes:
            rule = self._rule(node)
            if rule is None or not self._is_covered(rule):
                continue
            keys = [
                key
                for key, value in rule.defaults.items()
                if key in node.config
                and node.config[key] == value
                and type(node.config[key]) is type(value)
            ]
            if keys:
                found[node.path] = (node, keys)
        if found:
            names = sorted({key for _, keys in found.values() for key in keys})
            yield self._cleanup("defaults", found, names)

    def _empty_values(self) -> Iterator[Finding]:
        """Find keys without a value."""
        found = {}
        for node in self._nodes:
            keys = [
                key
                for key, value in node.config.items()
                if value in (None, "")
                and key not in ("icon", "name", "heading", "title")
            ]
            if keys:
                found[node.path] = (node, keys)
        if found:
            names = sorted({key for _, keys in found.values() for key in keys})
            finding = self._cleanup("empty_values", found, names)
            if any(node.type.startswith("custom:") for node, _ in found.values()):
                # Other cards could have a different meaning for nothing.
                finding.certainty = Certainty.LIKELY
            yield finding

    def _same_as_entity(self) -> Iterator[Finding]:
        """Find names and icons which the entity already has."""
        found = {}
        for node in self._nodes:
            rule = self._rule(node)
            entity = self.snapshot.entities.get(str(node.config.get("entity")))
            if entity is None or rule is None or rule.kind not in ("entity", "badge"):
                continue
            keys = [
                key
                for key, value in (("name", entity.name), ("icon", entity.icon))
                if value and node.config.get(key) == value
            ]
            if keys:
                found[node.path] = (node, keys)
        if found:
            names = sorted({key for _, keys in found.values() for key in keys})
            yield self._cleanup("same_as_entity", found, names)

    def _cleanup(
        self, key: str, found: Mapping[Path, tuple[Node, list[str]]], names: list[str]
    ) -> Finding:
        """Return a finding for keys which can be removed."""
        return Finding(
            key,
            Group.SIMPLIFY,
            Certainty.CERTAIN,
            Effort.NONE,
            [Place.of(node) for node, _ in found.values()],
            {
                "count": str(sum(len(keys) for _, keys in found.values())),
                "keys": ", ".join(names),
            },
            edits=[(path, without(*keys)) for path, (_, keys) in found.items()],
            decision=CLEANUP,
        )

    def _paths(self) -> Iterator[Finding]:
        """Find views without a stable address."""
        views = self.config.get("views", ())
        taken = {view.get("path") for view in views if isinstance(view, dict)}
        edits: list[tuple[Path, Change]] = []
        places = []
        for index, view in enumerate(views):
            if not isinstance(view, dict) or view.get("path") or "strategy" in view:
                continue
            title = str(view.get("title") or f"view {index + 1}")
            path = base = slugify(title, separator="-") or f"view-{index + 1}"
            number = 2
            while path in taken:
                path, number = f"{base}-{number}", number + 1
            taken.add(path)
            edits.append((("views", index), _with(path=path)))
            places.append(Place(title, "view"))
        if edits:
            yield Finding(
                "no_path",
                Group.SIMPLIFY,
                Certainty.CERTAIN,
                Effort.NONE,
                places,
                {"count": str(len(edits))},
                edits=edits,
                decision=CLEANUP,
            )

    # Helpers

    def _filters(self) -> Iterator[tuple[Node, Selection]]:
        """Yield all filter cards whose entities are known."""
        for node in self._nodes:
            if (selection := self._selections.get(node.path)) is not None:
                yield node, selection

    def _rule(self, node: Node) -> CardRule | None:
        """Return what is known about a card."""
        find = self.rules.badge if node.is_badge else self.rules.card
        return find(node.config)

    def _is_covered(self, rule: CardRule) -> bool:
        """Return True if the rules are made for the installed version."""
        versions = self.snapshot.versions
        if rule.family is None:
            successor = (rule.successor or {}).get("repository", "")
            installed = [
                versions.get(name.lower())
                for name in (rule.repository or "", successor)
            ]
            return not any(
                is_since(version, rule.checked) and not is_since(rule.checked, version)
                for version in installed
            )
        family = self.rules.families[rule.family]
        if rule.family == "native":
            return family.fits(self.snapshot.home_assistant) is not False
        return family.fits(versions.get(family.repository.lower())) is not False


# Reading cards


def _own(config: Config) -> Config:
    """Return a card without the cards inside of it."""
    return {
        key: value
        for key, value in config.items()
        if key not in ("cards", "card", "else", "tabs")
    }


def _entities(node: Node, *, own: bool = False) -> set[str]:
    """Return all entities of a card."""
    return entity_ids(_own(node.config) if own else node.config)


def _in_list(config: Config, entity: str) -> bool:
    """Return True if a card has a list with an entity."""
    items = config.get("entities")
    return isinstance(items, list) and any(
        (item.get("entity") if isinstance(item, dict) else item) == entity
        for item in items
    )


def _has_condition(node: Node) -> bool:
    """Return True if a card is only visible in some situations."""
    return any(
        "visibility" in item or item.get("type") == "conditional"
        for item in (*node.parents, node.config)
    )


def _title(config: Config) -> str:
    """Return the title of a card, or of the one inside of it."""
    inner = config.get("card")
    for item in (inner if isinstance(inner, dict) else {}, config):
        for key in ("title", "heading", "name"):
            if isinstance(value := item.get(key), str) and value:
                return value
    return ""


def _describe(rule: Config) -> str:
    """Return the conditions of a filter in one line."""
    return ", ".join(
        f"{key}: {value if isinstance(value, str) else json.dumps(value)}"
        for key, value in conditions(rule).items()
    )


def _actions(content: Any) -> Iterator[tuple[Path, Config]]:
    """Yield all actions of a card."""
    if isinstance(content, dict):
        for key, value in content.items():
            if key in ("cards", "card", "else"):
                continue
            if str(key).endswith("_action") and isinstance(value, dict):
                yield (key,), value
            else:
                for path, action in _actions(value):
                    yield (key, *path), action
    elif isinstance(content, list):
        for number, value in enumerate(content):
            for path, action in _actions(value):
                yield (number, *path), action


def _count_key(node: Node, item: Deprecation) -> int:
    """Return how often a key is used."""
    if item.actions:
        return sum(item.key in action for _, action in _actions(node.config))
    if not item.nested:
        return 1

    def count(content: Any) -> int:
        if isinstance(content, dict):
            return (item.key in content) + sum(map(count, content.values()))
        return sum(map(count, content)) if isinstance(content, list) else 0

    return count(_own(node.config))


def _state_rules(content: Any) -> Iterator[tuple[list[str], set[str]]]:
    """Yield entities together with the states their look depends on."""
    if isinstance(content, dict):
        entities = [
            str(item.get("entity") if isinstance(item, dict) else item)
            for item in (
                *as_list(content.get("entity")),
                *as_list(content.get("entities")),
            )
        ]
        if entities:
            text = json.dumps(content, ensure_ascii=False).replace('\\"', '"')
            states = set(_COMPARED_STATE.findall(text))
            if states and "unavailable" not in text:
                yield entities, states
                return
        for value in content.values():
            yield from _state_rules(value)
    elif isinstance(content, list):
        for value in content:
            yield from _state_rules(value)


def _elements(content: Any) -> dict[str, str]:
    """Return the entity of each element of a floor plan."""
    result: dict[str, str] = {}
    if isinstance(content, dict):
        elements = [
            *as_list(content.get("element")),
            *as_list(content.get("elements")),
        ]
        entities = [
            *as_list(content.get("entity")),
            *as_list(content.get("entities")),
        ]
        if len(elements) == len(entities):
            result |= {
                str(element): str(entity)
                for element, entity in zip(elements, entities, strict=True)
                if not isinstance(entity, dict)
            }
        for item in entities:
            if isinstance(item, dict) and "element" in item and "entity" in item:
                result[str(item["element"])] = str(item["entity"])
        for value in content.values():
            result |= _elements(value)
    elif isinstance(content, list):
        for value in content:
            result |= _elements(value)
    return result


def _differences(first: Config, second: Config) -> Iterator[tuple[str, str, str]]:
    """Yield elements which belong to different entities in both cards."""
    one, other = _elements(first), _elements(second)
    for element in sorted(one.keys() & other.keys()):
        if one[element] != other[element]:
            yield element, one[element], other[element]


def _orientation(first: Node, second: Node) -> tuple[str, str]:
    """Return for which orientation each of two cards is made."""
    texts = [
        json.dumps(_look(node.config), ensure_ascii=False) for node in (first, second)
    ]
    if _PORTRAIT.search(texts[0]) and not _LANDSCAPE.search(texts[0]):
        return "portrait", "landscape"
    if _LANDSCAPE.search(texts[1]) and not _PORTRAIT.search(texts[1]):
        return "portrait", "landscape"
    return "landscape", "portrait"


def _look(config: Config) -> dict[str, str]:
    """Return texts of a card which can say something about its format."""
    return {
        str(path[-1]): text
        for path, text in strings(config)
        if path and path[-1] in ("config", "image", "location", "name", "title")
    }


# Changes


def _replace(*cards: Config) -> Change:
    """Return a change to other cards. Size and visibility stay the same."""

    def change(card: Config) -> list[Config]:
        keep: Config = {
            key: value
            for key, value in card.items()
            if key in ("grid_options", "layout_options", "view_layout")
            and len(cards) == 1
        }
        return [{**keep, **deepcopy(new)} for new in cards]

    return change


def _with(**values: Any) -> Change:
    """Return a change which sets some keys."""
    return lambda card: [{**card, **values}]


def _only_for(card: Config, orientation: str) -> Config:
    """Show a card only for one orientation of the screen."""
    query = f"(orientation: {orientation})"
    return {**card, "visibility": [{"condition": "screen", "media_query": query}]}


def _show_only_for(orientation: str) -> Change:
    """Return a change which hides a card in the other orientation."""
    return lambda card: [_only_for(card, orientation)]


def _without_rules(part: str, rules: Iterable[Config]) -> Change:
    """Return a change which removes rules of a filter."""
    unwanted = [checksum(rule) for rule in rules]

    def change(card: Config) -> list[Config]:
        content = dict(card.get("filter") or {})
        content[part] = [
            rule
            for rule in as_list(content.get(part))
            if checksum(rule) not in unwanted
        ]
        if not content[part]:
            del content[part]
        return [{**card, "filter": content}]

    return change


def _translate_states(words: Mapping[str, str]) -> Change:
    """Return a change which replaces words by technical states."""

    def translate(content: Any, key: str = "") -> Any:
        if isinstance(content, dict):
            return {
                name: translate(item, base_name(name)) for name, item in content.items()
            }
        if isinstance(content, list):
            return [translate(item, key) for item in content]
        return words.get(content, content) if key == "state" else content

    return lambda card: [{**card, "filter": translate(card.get("filter"))}]


def _without_entity(entity: str) -> Change:
    """Return a change which removes an entity from a list."""

    def change(card: Config) -> list[Config]:
        items = [
            item
            for item in card.get("entities", ())
            if (item.get("entity") if isinstance(item, dict) else item) != entity
        ]
        return [{**card, "entities": items}] if items else []

    return change


def _migration(item: Deprecation) -> Change:
    """Return a change which uses the new key."""
    if item.actions or item.nested:
        return lambda card: [_rename_nested(card, item)]
    if item.key == "layout_options":
        return _grid_options
    if item.key == "entities" and item.use == "target":
        return lambda card: [
            {
                **{key: value for key, value in card.items() if key != "entities"},
                "target": {"entity_id": as_list(card["entities"])},
            }
        ]
    if item.key == "display_type" and item.use == "show_name":
        return _badge_display
    values = item.values

    def change(card: Config) -> list[Config]:
        value = card[item.key]
        text = str(value).lower() if isinstance(value, bool) else str(value)
        result = {key: old for key, old in card.items() if key != item.key}
        if not values:
            result.setdefault(item.use, value)
        elif text in values:
            result.setdefault(item.use, values[text])
        return [result]

    return change


def _rename_nested(content: Any, item: Deprecation) -> Any:
    """Rename a key everywhere inside of a card, but not in the cards within it."""
    if isinstance(content, dict):
        result = {}
        is_action = content.get("action") in ("call-service", "perform-action")
        for key, value in content.items():
            new = item.use if key == item.key and (item.nested or is_action) else key
            if key in ("cards", "card", "else"):
                result[key] = value
            else:
                result[new] = _rename_nested(value, item)
        if item.key == "service" and result.get("action") == "call-service":
            result["action"] = "perform-action"
        return result
    if isinstance(content, list):
        return [_rename_nested(value, item) for value in content]
    return content


def _grid_options(card: Config) -> list[Config]:
    """Use the newer key for the size. One old column has the width of three new ones."""
    old = card.get("layout_options") or {}
    new = dict(card.get("grid_options") or {})
    for key, value in old.items():
        name = str(key).removeprefix("grid_")
        if "columns" in name and isinstance(value, int):
            value = value * 3
        new.setdefault(name, value)
    result = {key: value for key, value in card.items() if key != "layout_options"}
    return [{**result, "grid_options": new} if new else result]


def _badge_display(badge: Config) -> list[Config]:
    """Use the newer keys for what a badge shows."""
    kind = badge.get("display_type")
    result = {key: value for key, value in badge.items() if key != "display_type"}
    if kind == "complete":
        result.setdefault("show_name", True)
    elif kind == "minimal":
        result.setdefault("show_state", False)
    return [result]


def _state_of(config: Config) -> str:
    """Return the first state in the rules of a filter."""
    return next(
        (
            str(value)
            for rule in rules_of(config, "include")
            for key, value in rule.items()
            if base_name(key) == "state"
        ),
        "",
    )


def _merge_filters(states: list[str]) -> Change:
    """Return a change to one filter for all states, in the same order as before."""

    def change(card: Config) -> list[Config]:
        result = deepcopy(card)
        content = result.get("filter", {})
        for part in ("include", "exclude"):
            rules = [
                {key: value for key, value in rule.items() if base_name(key) != "state"}
                for rule in rules_of(card, part)
            ]
            rules = [deepcopy(rule) for rule in rules if conditions(rule)]
            for rule in rules:
                if isinstance(options := rule.get("options"), dict):
                    options.pop("color", None)
            content.pop(part, None)
            if rules:
                content[part] = rules
        result["sort"] = {"method": "state"}
        if states != sorted(states):
            result["sort"]["reverse"] = True
        if isinstance(inner := result.get("card"), dict):
            inner.pop("title", None)
        return [result]

    return change


def _use_statistics(hours: float) -> Change:
    """Return a change to a chart with hourly values."""
    return lambda card: [_statistics_graph(card, hours)]


def _statistics_graph(config: Config, hours: float) -> Config:
    """Return a chart with hourly values instead of every single change."""
    keep = {
        key: value
        for key, value in config.items()
        if key
        in ("title", "entities", "grid_options", "visibility", "logarithmic_scale")
    }
    return {
        "type": "statistics-graph",
        **keep,
        "days_to_show": max(1, round(hours / 24)),
        "period": "hour" if hours <= 14 * 24 else "day",
        "stat_types": ["mean", "min", "max"],
    }


def _native_list(
    node: Node, entities: list[str], snapshot: Snapshot
) -> tuple[str, list[Config]] | None:
    """Return native cards with a fixed list instead of a filter."""
    rules = rules_of(node.config, "include")
    states = [
        str(value)
        for rule in rules
        for key, value in rule.items()
        if base_name(key) == "state" and isinstance(value, str | int | float)
    ]
    moving = any(
        is_moving(rule) for rule in (*rules, *rules_of(node.config, "exclude"))
    )
    names = sorted(entities, key=lambda item: _natural(snapshot.name(item)))
    title = _title(node.config)
    inner = node.config.get("card")
    inner = deepcopy(inner) if isinstance(inner, dict) else {"type": "entities"}
    options: Config = next(
        (rule["options"] for rule in rules if isinstance(rule.get("options"), dict)), {}
    )
    limits = [float(found[1]) for state in states if (found := _NUMBER.match(state))]
    classes = {snapshot.attributes(item).get("device_class") for item in names}

    if limits and len(classes) == 1 and classes <= {"power", "energy"}:
        card: Config = {"type": "distribution", "entities": names}
        return "distribution", [{**({"title": title} if title else {}), **card}]
    if limits:
        shown = {key: value for key, value in inner.items() if key != "entities"}
        if inner.get("type") not in ("entities", "glance"):
            shown = {"type": "glance", **({"title": title} if title else {})}
        return "threshold", [
            {
                "type": "entity-filter",
                "entities": names,
                "conditions": [{"condition": "numeric_state", "above": limits[0]}],
                "card": shown,
            }
        ]
    look = {key: value for key, value in options.items() if not is_template(value)}
    look = {"type": "tile"} | look if look.get("type") else {"type": "tile"}
    if len(states) == 1 and all(is_moving(rule) for rule in rules):
        tiles = [
            {
                **look,
                "entity": item,
                "visibility": [
                    {"condition": "state", "entity": item, "state": states[0]}
                ],
            }
            for item in names
        ]
        return "visibility", tiles
    if moving:
        return None
    if inner.get("type") in ("entities", "glance") and not options.get("type"):
        return "list", [{**inner, "entities": names}]
    return "tiles", [{**look, "entity": item} for item in names]


def _natural(name: str) -> list[tuple[int, str]]:
    """Return a key which sorts "Plug 10" after "Plug 9"."""
    return [
        (int(part), "") if part.isdigit() else (-1, part.lower())
        for part in re.split(r"(\d+)", name)
        if part
    ]


def to_sections(view: Config) -> list[Config]:
    """Return a view with sections. Large cards get one of their own."""
    sections: list[Config] = []
    small: list[Config] = []

    def finish() -> None:
        if small:
            sections.append({"type": "grid", "cards": list(small)})
            small.clear()

    for card in view.get("cards", ()):
        if not isinstance(card, dict):
            continue
        if card.get("type") in ("tile", "button", "sensor", "gauge"):
            small.append(card)
        elif card.get("type") == "heading":
            finish()
            small.append(card)
        else:
            finish()
            wide = {
                **card,
                "grid_options": card.get("grid_options", {"columns": "full"}),
            }
            sections.append({"type": "grid", "cards": [wide]})
    finish()
    rest = {key: value for key, value in view.items() if key not in ("cards", "type")}
    return [{**rest, "type": "sections", "max_columns": 4, "sections": sections}]
