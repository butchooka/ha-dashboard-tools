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
    filters_of,
    matches,
    rules_of,
)
from .findings import CLEANUP, Advice, Change, Finding, remove_card, without
from .neutral import as_list
from .rules import CardRule, Config, Deprecation, Rules, is_same_release, is_since
from .snapshot import Entity, Snapshot
from .walk import Node, Path, checksum, entity_ids, own, strings, walk

FILTER = "custom:auto-entities"

# Integrations create these entities only when they are needed.
_TEMPORARY_DOMAINS = {"geo_location"}
# More names would not help to recognize the problem.
_MANY_NAMES = 5
# Two cards with this share of common entities show the same.
_SAME_CARD = 0.8
_SAME_CARD_ENTITIES = 5
_CONTROLLED = {"climate", "cover", "light", "media_player", "switch"}
_COMPARED_STATE = re.compile(r"state\s*===?\s*[\"'](\w+)[\"']")
_LANDSCAPE = re.compile(r"landscape|quer|horizontal|desktop|wide", re.IGNORECASE)
_PORTRAIT = re.compile(r"portrait|hoch|vertical|mobile|phone|handy", re.IGNORECASE)


@dataclass(slots=True)
class Checker:
    """All checks for a dashboard."""

    config: Config
    snapshot: Snapshot
    rules: Rules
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
        )
        found = [finding for check in checks for finding in check()]
        order = list(Group)
        return sorted(found, key=lambda finding: order.index(finding.group))

    # Errors

    def _empty_filters(self) -> Iterator[Finding]:
        """Find filters which can never show anything."""
        for node, selection in self._filters():
            rules = filters_of(node.config, "include")
            if selection.template or not rules:
                continue
            empty = [
                rule
                for rule, found in zip(rules, selection.includes, strict=True)
                if not found and not self._is_waiting(rule)
            ]
            if not selection.possible and len(empty) < len(rules):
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
            if empty:
                yield Finding(
                    "filter_rule_empty",
                    Group.ERROR,
                    Certainty.LIKELY,
                    Effort.LOW,
                    [Place.of(node)],
                    {"filter": ", ".join(map(_describe, empty))},
                )

    def _is_waiting(self, rule: Config) -> bool:
        """Return True if a rule without a result can find something later."""
        if any(domain in _describe(rule) for domain in _TEMPORARY_DOMAINS):
            return True
        return any(
            matches(entity, rule, self.snapshot, moving=False)
            for entity in self.snapshot.entities.values()
            if not entity.has_state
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
                change = _translate_states(states)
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
                    edits=[(node.path, change)],
                    decision=CLEANUP,
                    advice=self._effect(node, change(node.config)[0]),
                )

    def _effect(self, node: Node, new: Config) -> list[Advice]:
        """Return which entities a corrected filter hides or shows right now."""
        if (old := self._selections.get(node.path)) is None or old.template:
            return []
        now = set(evaluate(new, self.snapshot).current)
        numbers = {"before": str(len(old.current)), "after": str(len(now))}
        return [Advice("matches", numbers)] + [
            Advice(key, {"entities": self._names(items)})
            for key, items in (
                ("wrongly_shown", set(old.current) - now),
                ("wrongly_hidden", now - set(old.current)),
            )
            if items
        ]

    def _names(self, entities: Iterable[str]) -> str:
        """Return the names of some entities."""
        names = sorted(map(self.snapshot.name, entities))
        more = f" (+{len(names) - _MANY_NAMES})" if len(names) > _MANY_NAMES else ""
        return ", ".join(names[:_MANY_NAMES]) + more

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
            content = own(node.config)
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
            for entity_id in _entities(node, only_own=True):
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
        used = {
            entity for node in self._nodes for entity in _entities(node, only_own=True)
        }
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
        for item in self.rules.all_deprecated:
            if item.since and not is_since(self.snapshot.home_assistant, item.since):
                # Nobody can do anything before the update.
                continue
            nodes = [node for node in self._nodes if self._uses(node, item)]
            if not nodes:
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
        if not self._knows_replacement(node, item):
            return False
        if item.nested:
            return _count_key(node, item) > 0
        return item.key in node.config

    def _knows_replacement(self, node: Node, item: Deprecation) -> bool:
        """Return False if the installed card would ignore the new key."""
        rule = self._rule(node)
        if rule is None:
            return True
        if rule.family is None:
            installed = self.snapshot.versions.get((rule.repository or "").lower())
            # Without a known version, the suggestion could break the card.
            return item.version is None or is_since(installed, item.version)
        family = self.rules.families[rule.family]
        installed = self.snapshot.versions.get(family.repository.lower())
        return installed is None or is_since(installed, family.first_version)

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
        """Mention changes of the installed version which affect this dashboard."""
        cards = Counter(
            node.type for node in self._nodes if node.type.startswith("custom:")
        )
        for item in self.rules.families["native"].announcements:
            if cards and is_same_release(self.snapshot.home_assistant, item["since"]):
                yield Finding(
                    item["key"],
                    Group.FUTURE,
                    Certainty.POSSIBLE,
                    Effort.LOW,
                    [],
                    {"cards": ", ".join(sorted(cards)), "version": item["since"]},
                    source=item["source"],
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


def _entities(node: Node, *, only_own: bool = False) -> set[str]:
    """Return all entities of a card."""
    return entity_ids(own(node.config) if only_own else node.config)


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

    return count(own(node.config))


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
        result = [{**keep, **deepcopy(new)} for new in cards]
        if shown := as_list(card.get("visibility")):
            for new in result:
                new["visibility"] = [*deepcopy(shown), *new.get("visibility", ())]
        return result

    return change


def _only_for(card: Config, orientation: str) -> Config:
    """Show a card only for one orientation of the screen."""
    query = f"(orientation: {orientation})"
    return {**card, "visibility": [{"condition": "screen", "media_query": query}]}


def _show_only_for(orientation: str) -> Change:
    """Return a change which hides a card in the other orientation."""
    return lambda card: [_only_for(card, orientation)]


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
