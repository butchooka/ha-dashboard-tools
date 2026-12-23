"""Questions which the user answers by comparing real cards."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from .const import Letter
from .rules import Config
from .walk import Node, Path, entity_ids, own, walk


@dataclass(frozen=True, slots=True)
class Place:
    """Where a card is."""

    view: str
    card: str
    title: str = ""
    # Number of the view, and the way to the card if it is known
    index: int = 0
    path: Path = ()

    @classmethod
    def of(cls, node: Node) -> Place:
        """Return the place of a card."""
        return cls(node.view_title, node.type, node.title, node.view, node.path)


def places_of(source: Config, entities: Collection[str]) -> dict[str, list[Place]]:
    """Return which cards of a dashboard mention some entities."""
    result: dict[str, list[Place]] = {entity: [] for entity in entities}
    for node in walk(source) if entities else ():
        for entity in entity_ids(own(node.config)) & result.keys():
            result[entity].append(Place.of(node))
    return result


@dataclass(slots=True)
class Option:
    """One possible answer, with the cards it creates."""

    # Key of the texts
    key: str
    cards: list[Config]
    # Additional views, for example with the content of a room
    views: list[Config] = field(default_factory=list)
    # What does not work any more
    lost: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Decision:
    """A question for all cards with the same problem."""

    # Stays the same when the dashboard is read again
    key: str
    # Key of the texts
    kind: str
    placeholders: dict[str, str]
    # Options of the first place, they are the example
    options: list[Option]
    recommended: int
    places: list[Place] = field(default_factory=list)

    @property
    def letters(self) -> list[Letter]:
        """Return the possible answers."""
        return list(Letter)[: len(self.options)]

    @property
    def default(self) -> Letter:
        """Return the recommended answer."""
        return self.letters[self.recommended]


class Decisions:
    """All questions of a project, together with the answers so far."""

    def __init__(self, choices: Mapping[str, str]) -> None:
        """Initialize."""
        self._choices = choices
        self.items: dict[str, Decision] = {}

    def choose(
        self,
        key: str,
        kind: str,
        options: Sequence[Option],
        place: Place,
        /,
        recommended: int = 0,
        **placeholders: str,
    ) -> Option:
        """Return the option for a card, and remember the question."""
        decision = self.items.get(key)
        if decision is None:
            decision = Decision(key, kind, placeholders, list(options), recommended)
            self.items[key] = decision
        decision.places.append(place)
        letter = self.answer(decision)
        # Not every card with the same question has the same number of options.
        return options[min(decision.letters.index(letter), len(options) - 1)]

    def current(self, key: str, default: Letter) -> str:
        """Return the answer to a question which is only asked later."""
        return self._choices.get(key, default)

    def answer(self, decision: Decision) -> Letter:
        """Return what the user has chosen, or the recommendation."""
        chosen = self._choices.get(decision.key)
        if chosen in decision.letters:
            return Letter(chosen)
        return decision.default
