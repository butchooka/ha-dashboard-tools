"""What a check has found, and how a dashboard changes with it."""

from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field

from .const import Certainty, Effort, Group
from .decisions import Place
from .rules import Config
from .walk import Path, checksum, get

# Gets a card and returns what replaces it, that can also be nothing.
type Change = Callable[[Config], list[Config]]

# All corrections which nobody can see are one decision.
CLEANUP = "cleanup"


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


def remove_card(card: Config) -> list[Config]:
    """Remove a card."""
    return []


def without(*keys: str) -> Change:
    """Return a change which removes some keys."""
    return lambda card: [{key: value for key, value in card.items() if key not in keys}]
