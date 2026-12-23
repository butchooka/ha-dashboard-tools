"""Test the view in which the user compares the options."""

from typing import Any

from custom_components.dashboard_tools.board import decisions_view
from custom_components.dashboard_tools.decisions import Decision, Option, Place
from custom_components.dashboard_tools.report import places_text
from custom_components.dashboard_tools.rules import Config

from .test_translations import for_dashboards

OPEN = {"condition": "state", "entity": "binary_sensor.door", "state": "on"}
NOTE = "Only visible while the condition of the card is met."


def show(*cards: list[Config], kind: str = "list") -> list[tuple[list[Config], str]]:
    """Return the cards and the notes of all options."""
    keys = ("original", "single", "omit")
    options = [Option(key, items) for key, items in zip(keys, cards, strict=False)]
    decision = Decision(
        "key", kind, {"card": "entities"}, options, 0, [Place("Home", "Garden")]
    )
    view = decisions_view([decision], for_dashboards("en"), {})
    result = []
    for card in view["sections"][-1]["cards"]:
        if card["type"] == "vertical-stack":
            _, *shown = card["cards"]
            notes = [item["content"] for item in shown if item["type"] == "markdown"]
            others = [item for item in shown if item["type"] != "markdown"]
            result.append((others, " ".join(notes)))
    return result


def tile(entity: str, **more: Any) -> Config:
    """Return a tile."""
    return {"type": "tile", "entity": entity, **more}


def test_places() -> None:
    """Test that a long list of places gets shorter."""
    words = for_dashboards("en")
    places = [Place("Home", "custom:auto-entities", "Windows"), Place("Home", "tile")]
    assert places_text([], words) == ""
    assert places_text(places * 3, words) == (
        'Home > auto-entities "Windows", Home > tile'
    )
    places += [Place("Garden", "tile"), Place("Attic", "tile"), Place("Hall", "tile")]
    assert places_text(places, words) == "Home (2), Garden, Attic, Hall"


def test_hidden_cards_can_be_compared() -> None:
    """Test that a condition of all options does not hide them here."""
    own = {"condition": "state", "state_not": "unavailable"}
    wide = {"condition": "screen", "media_query": "(min-width: 800px)"}
    before = tile("switch.pump", visibility=[OPEN, own])
    after = [
        tile("light.a", visibility=[wide, OPEN, {**own, "entity": "switch.pump"}]),
        tile("light.b", visibility=[OPEN, {**own, "entity": "switch.pump"}]),
    ]
    (first, note), (second, other_note) = show([before], after)
    assert first == [tile("switch.pump")]
    assert second == [tile("light.a", visibility=[wide]), tile("light.b")]
    assert not note
    assert not other_note
    # The dashboard itself keeps all conditions.
    assert before["visibility"] == [OPEN, own]


def test_note_for_cards_which_can_be_hidden() -> None:
    """Test the explanation if there is nothing to see at the moment."""
    window = tile("binary_sensor.window", visibility=[OPEN])
    options = [
        [{"type": "custom:auto-entities", "show_empty": False}],
        [{"type": "grid", "cards": [window, window]}],
        [{"type": "grid", "cards": [window, tile("light.a")]}],
    ]
    assert [note for _, note in show(*options)] == [NOTE, NOTE, ""]
    conditional = {"type": "conditional", "conditions": [OPEN], "card": tile("light.a")}
    options = [[conditional], [{"type": "grid", "cards": []}], []]
    notes = [note for _, note in show(*options)]
    assert notes == [NOTE, "", "No card is left here."]
