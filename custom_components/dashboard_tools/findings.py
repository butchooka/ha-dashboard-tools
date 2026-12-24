"""What a check has found, and how a dashboard changes with it."""

from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from .const import Certainty, Effort, Group
from .decisions import Place
from .rules import Config
from .walk import Node, Path, checksum, get, view_title

# Gets a card and returns what replaces it, that can also be nothing.
type Change = Callable[[Config], list[Config]]

# All corrections which nobody can see are one decision.
CLEANUP = "cleanup"


@dataclass(frozen=True, slots=True)
class Advice:
    """An additional sentence for exactly this dashboard."""

    # Key of the text
    key: str
    placeholders: dict[str, str] = field(default_factory=dict)


class Kind(StrEnum):
    """What the user does with some code."""

    CARD = "card"
    SEVERAL = "several"
    BADGE = "badge"
    REMOVE = "remove"
    VIEW = "view"
    HELPER = "helper"


@dataclass(frozen=True, slots=True)
class Snippet:
    """Code to copy, or a card to delete."""

    kind: Kind
    place: Place
    # None if there is nothing to copy
    code: Any = None


@dataclass(slots=True)
class Finding:
    """A problem, or something that can be simpler."""

    # Key of the texts
    key: str
    group: Group
    certainty: Certainty
    effort: Effort
    places: list[Place]
    placeholders: dict[str, str] = field(default_factory=dict)
    # Where it says that something is deprecated
    source: str | None = None
    edits: list[tuple[Path, Change]] = field(default_factory=list)
    # Findings with the same key are decided together, None without a suggestion
    # which can be applied automatically.
    decision: str | None = None
    # The first card before and after the change
    before: list[Config] = field(default_factory=list)
    after: list[Config] = field(default_factory=list)
    # Both depend on the current states, so they are no part of the fingerprint.
    advice: list[Advice] = field(default_factory=list)
    snippets: list[Snippet] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Return something by which an accepted finding is recognized later.

        Numbers such as the measured load change by themselves, so they do not count.
        With another card, it is a new finding.
        """
        details = {
            name: value
            for name, value in self.placeholders.items()
            if any(char.isalpha() for char in value)
        }
        cards = sorted({(place.view, place.card, place.title) for place in self.places})
        return checksum([self.key, details, cards])[:16]


def apply(config: Config, edits: Iterable[tuple[Path, Change]]) -> Config:
    """Return a copy of a dashboard with some changes."""
    result = deepcopy(config)
    by_path: dict[Path, list[Change]] = {}
    for path, change in edits:
        by_path.setdefault(path, []).append(change)
    # Inner cards first, and from the end of each list, so all paths stay valid.
    for path in sorted(by_path, key=lambda item: (len(item), item), reverse=True):
        parent, key = get(result, path[:-1]), path[-1]
        cards = [parent[key]]
        for change in by_path[path]:
            cards = [new for card in cards for new in change(deepcopy(card))]
        if isinstance(parent, list) and isinstance(key, int):
            parent[key : key + 1] = cards
        elif len(cards) == 1:
            parent[key] = cards[0]
        else:
            parent[key] = {"type": "vertical-stack", "cards": cards}
    return result


def snippets_of(config: Config, finding: Finding) -> list[Snippet]:
    """Return the code with which a user makes the same change by hand.

    The dialogs of Home Assistant edit a complete card, so changes inside of a stack
    belong to the code of the stack.
    """
    groups: dict[Path, list[tuple[Path, Change]]] = {}
    for path, change in finding.edits:
        outer = _outermost(path)
        groups.setdefault(outer, []).append(((0, *path[len(outer) :]), change))
    result = []
    for outer, edits in sorted(groups.items()):
        old = get(config, outer)
        # The list is no dashboard, but the changes only need the paths.
        cards: Any = apply([old], edits)  # type: ignore[arg-type]
        index = int(outer[1])
        name = view_title(config["views"][index], index)
        if len(outer) == 2:
            place = Place(name, "view", "", index, outer)
            result.append(Snippet(Kind.VIEW, place, cards[0]))
            continue
        node = Node(outer, old, index, name)
        place = Place(name, node.type, node.title, index, outer)
        if not cards:
            result.append(Snippet(Kind.REMOVE, place))
        elif len(cards) == 1:
            kind = Kind.BADGE if "badges" in outer else Kind.CARD
            result.append(Snippet(kind, place, cards[0]))
        else:
            result.append(Snippet(Kind.SEVERAL, place, _together(cards)))
    return result


def _outermost(path: Path) -> Path:
    """Return the path of the outermost card, or the one of the view."""
    if len(path) <= 2:
        return path
    start = 2
    while path[start] in ("sections", "sidebar"):
        start += 2 if path[start] == "sections" else 1
    return path[: start + 2]


def _together(cards: list[Config]) -> Config:
    """Put several cards into one, because only one can be pasted at a time."""
    wide = any(card.get("grid_options", {}).get("columns") == 12 for card in cards)
    return {
        "type": "grid",
        "columns": 1 if wide else 2,
        "square": False,
        "cards": [
            {key: value for key, value in card.items() if key != "grid_options"}
            for card in cards
        ],
    }


def remove_card(card: Config) -> list[Config]:
    """Remove a card."""
    return []


def without(*keys: str) -> Change:
    """Return a change which removes some keys."""
    return lambda card: [{key: value for key, value in card.items() if key not in keys}]
