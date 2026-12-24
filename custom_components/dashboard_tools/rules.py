"""Knowledge about cards. It is kept in files which are independent of the code."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
import json
from pathlib import Path
import re
from typing import Any

FOLDER = Path(__file__).parent / "rules"
FAMILIES = ("native", "mushroom", "bubble")

type Config = dict[str, Any]


@dataclass(frozen=True, slots=True)
class CardRule:
    """What is known about one type of card or badge."""

    type: str
    # None for cards which do not belong to a family
    family: str | None
    # How to treat it, for example "entity", "heading", or "container"
    kind: str | None = None
    # Further keys which have to match, for cards which contain several ones
    match: Mapping[str, str] = field(default_factory=dict)
    # All keys, or None if they are not known
    keys: frozenset[str] | None = None
    defaults: Mapping[str, Any] = field(default_factory=dict)
    # Domains for which the card is used when a dashboard is converted
    write: tuple[str, ...] = ()
    # Neutral property and where the card keeps it
    map: Mapping[str, Any] = field(default_factory=dict)
    # Controls, with the names of the native card features
    features: Any = field(default_factory=dict)
    native_features: bool = False
    # Key with the cards inside of this one
    children: str | None = None
    # Known keys without a counterpart in other families, only the look is different
    lost: frozenset[str] = frozenset()
    # The same for keys which do something
    functions: frozenset[str] = frozenset()
    # Only for other cards
    repository: str | None = None
    # Version for which the keys were compared
    checked: str | None = None
    successor: Mapping[str, str] | None = None
    # The project does not get any updates
    archived: bool = False
    state_templates: bool = False

    @property
    def custom(self) -> bool:
        """Return True if it does not come with Home Assistant."""
        return self.type.startswith("custom:")

    def suits(self, domain: str) -> bool:
        """Return True if the card is made for a domain."""
        return domain in self.write or "*" in self.write


@dataclass(frozen=True, slots=True)
class Deprecation:
    """A key which will be replaced by another one."""

    key: str
    use: str
    source: str
    cards: frozenset[str] = frozenset()
    badges: frozenset[str] = frozenset()
    # Applies to all actions
    actions: bool = False
    # The key can be anywhere inside of the card
    nested: bool = False
    # First version with the replacement, or None if it already exists
    since: str | None = None
    # First version of the card which knows the replacement, for cards of others
    version: str | None = None
    values: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Family:
    """All cards which belong together, and the versions the rules are made for."""

    key: str
    name: str
    repository: str
    # Part of the address of the resource
    resource: str | None
    first_version: str
    below_version: str
    checked_version: str
    checked_date: str
    keys: frozenset[str]
    # Controls of the cards, and the domains they are for
    features: Mapping[str, tuple[str, ...]]
    cards: Mapping[str, CardRule]
    badges: Mapping[str, CardRule]
    deprecated: tuple[Deprecation, ...]
    announcements: tuple[Mapping[str, str], ...]

    def fits(self, version: str | None) -> bool | None:
        """Return if the rules are made for a version, None if nobody knows."""
        if not _numbers(version):
            return None
        return is_since(version, self.first_version) and not self.newer(version)

    def newer(self, version: str | None) -> bool:
        """Return True if a version is too new for the rules."""
        return is_since(version, self.below_version)


def is_since(version: str | None, since: str | None) -> bool:
    """Return True if a version is not older than another one."""
    first, second = _numbers(version), _numbers(since)
    if not first or not second:
        return False
    length = max(len(first), len(second))
    return _padded(first, length) >= _padded(second, length)


def is_same_release(version: str | None, release: str) -> bool:
    """Return True for all patches of a release, for example 2027.1.3 and 2027.1."""
    wanted = _numbers(release)
    return _numbers(version)[: len(wanted)] == wanted


def _numbers(version: str | None) -> tuple[int, ...]:
    """Return the numbers of a version. A beta counts as the finished version."""
    found = re.match(r"v?(\d+(?:\.\d+)*)", version or "")
    return tuple(int(part) for part in found[1].split(".")) if found else ()


def _padded(numbers: tuple[int, ...], length: int) -> tuple[int, ...]:
    """Return numbers with zeros at the end, so that 1.2 is the same as 1.2.0."""
    return numbers + (0,) * (length - len(numbers))


@dataclass(frozen=True)
class Rules:
    """Everything from the files."""

    families: Mapping[str, Family]
    cards: Mapping[str, CardRule]
    deprecated: tuple[Deprecation, ...]
    extension_keys: frozenset[str]
    state_words: Mapping[str, str]

    def card(self, config: Config) -> CardRule | None:
        """Return the rule for a card."""
        return _find(self._all_cards, config)

    def badge(self, config: Config) -> CardRule | None:
        """Return the rule for a badge."""
        return _find(self._all_badges, {"type": "entity", **config})

    def feature_suits(self, feature: str, domain: str) -> bool:
        """Return True if a control is made for a domain."""
        domains = self.families["native"].features.get(feature, ("*",))
        return domain in domains or "*" in domains

    @cached_property
    def common_keys(self) -> frozenset[str]:
        """Return the keys which every card can have."""
        return self.families["native"].keys

    @cached_property
    def _all_cards(self) -> dict[str, list[CardRule]]:
        return _by_type(
            rule
            for cards in (*(item.cards for item in self.families.values()), self.cards)
            for rule in cards.values()
        )

    @cached_property
    def _all_badges(self) -> dict[str, list[CardRule]]:
        return _by_type(
            rule for item in self.families.values() for rule in item.badges.values()
        )

    @cached_property
    def all_deprecated(self) -> tuple[Deprecation, ...]:
        """Return the keys of all files which will be replaced."""
        return (
            *(item for family in self.families.values() for item in family.deprecated),
            *self.deprecated,
        )


def _by_type(rules: Iterator[CardRule]) -> dict[str, list[CardRule]]:
    """Return the rules for each type."""
    result: dict[str, list[CardRule]] = {}
    for rule in rules:
        result.setdefault(rule.type, []).append(rule)
    return result


def _find(rules: Mapping[str, list[CardRule]], config: Config) -> CardRule | None:
    """Return the first rule which matches."""
    return next(
        (
            rule
            for rule in rules.get(str(config.get("type")), [])
            if all(config.get(key) == value for key, value in rule.match.items())
        ),
        None,
    )


def _card_rule(name: str, family: str | None, data: Mapping[str, Any]) -> CardRule:
    """Return a rule from the content of a file."""
    options = {
        key: value
        for key, value in data.items()
        # Only the script which looks for new releases needs the latest one.
        if key not in ("functions", "keys", "latest", "lost", "write")
    }
    return CardRule(
        type=name.partition("#")[0],
        family=family,
        keys=frozenset(data["keys"]) if "keys" in data else None,
        lost=frozenset(data.get("lost", ())),
        functions=frozenset(data.get("functions", ())),
        write=tuple(data.get("write", ())),
        **options,
    )


def _deprecations(data: Mapping[str, Any]) -> tuple[Deprecation, ...]:
    """Return the replaced keys of a file."""
    result = []
    for item in data.get("deprecated", ()):
        options = {
            key: value for key, value in item.items() if key not in ("cards", "badges")
        }
        result.append(
            Deprecation(
                cards=frozenset(item.get("cards", ())),
                badges=frozenset(item.get("badges", ())),
                **options,
            )
        )
    return tuple(result)


def _family(data: Mapping[str, Any]) -> Family:
    """Return a family from the content of its file."""
    key = data["family"]
    return Family(
        key=key,
        name=data["name"],
        repository=data["repository"],
        resource=data.get("resource"),
        first_version=data["versions"]["from"],
        below_version=data["versions"]["below"],
        checked_version=data["checked"]["version"],
        checked_date=data["checked"]["date"],
        keys=frozenset(data.get("keys", ())),
        features={
            name: tuple(domains) for name, domains in data.get("features", {}).items()
        },
        cards={
            name: _card_rule(name, key, item) for name, item in data["cards"].items()
        },
        badges={
            name: _card_rule(name, key, item) for name, item in data["badges"].items()
        },
        deprecated=_deprecations(data),
        announcements=tuple(data.get("announcements", ())),
    )


def load_rules() -> Rules:
    """Read all files. This has to run in the executor."""
    contents = {
        name: json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
        for name in (*FAMILIES, "cards")
    }
    other = contents["cards"]
    return Rules(
        families={name: _family(contents[name]) for name in FAMILIES},
        cards={
            name: _card_rule(name, None, item) for name, item in other["cards"].items()
        },
        deprecated=_deprecations(other),
        extension_keys=frozenset(other["extension_keys"]),
        state_words={
            word: state
            for state, words in other["state_words"].items()
            for word in words
        },
    )
