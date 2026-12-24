"""Test the new dashboard after a check."""

from typing import Any

from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.convert import Result
from custom_components.dashboard_tools.findings import apply, remove_card, without
from custom_components.dashboard_tools.optimize import optimize
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.walk import checksum, entity_ids

from .builders import (
    RULES,
    clean_dashboard,
    clean_home,
    problem_dashboard,
    problem_home,
)


def simplify(choices: dict[str, str] | None = None) -> tuple[Config, Result]:
    """Return the dashboard with problems, and the new one."""
    source, home = problem_dashboard(), problem_home()
    before = checksum(source)
    findings = Checker(source, home, RULES).run()
    result = optimize(
        source, findings, home, choices or {}, source_path="old", target_path="new"
    )
    assert checksum(source) == before
    return source, result


def view(config: Config, title: str) -> Config:
    """Return a view."""
    return next(view for view in config["views"] if view.get("title") == title)


def test_recommendations() -> None:
    """Test the result if the user follows all suggestions."""
    source, result = simplify()
    keys = {decision.kind for decision in result.decisions}
    assert keys == {"cleanup", "filter_empty", "cards_at_once"}
    assert result.decisions[0].kind == "cleanup"
    assert {decision.default for decision in result.decisions} == {"b"}

    new = result.config
    assert [item["title"] for item in new["views"]] == [
        item["title"] for item in source["views"]
    ]
    first, second = view(new, "Floor plan")["cards"]
    assert "landscape" in first["visibility"][0]["media_query"]
    assert "portrait" in second["visibility"][0]["media_query"]
    # The corrections without a visible effect are also there.
    action = first["config"]["rules"][0]["tap_action"]
    assert action["data"] == {"entity_id": "light.hall_left"}
    network, _ = view(new, "Network")["cards"]
    assert network["filter"]["exclude"] == [{"state": "unavailable"}]
    assert len(view(new, "Solar")["cards"]) == len(view(source, "Solar")["cards"]) - 1
    # Everything which is only a matter of taste stays.
    for title in ("Home", "Devices", "Garden", "Music"):
        assert view(new, title) == view(source, title)
    assert not result.missing_entities


def test_nothing_accepted() -> None:
    """Test that the copy is the same if the user wants to keep everything."""
    source, result = simplify()
    choices = {decision.key: "a" for decision in result.decisions}
    _, result = simplify(choices)
    assert result.config == source
    assert {decision.default for decision in result.decisions} == {"b"}


def test_single_answers() -> None:
    """Test that every answer only changes its own cards."""
    source, result = simplify()
    keep: dict[str, str] = {decision.key: "a" for decision in result.decisions}
    for decision in result.decisions:
        _, result = simplify({**keep, decision.key: "b"})
        changed = [
            old["title"]
            for old, new in zip(source["views"], result.config["views"], strict=True)
            if old != new
        ]
        if decision.kind != "cleanup":
            assert changed == list(
                dict.fromkeys(place.view for place in decision.places)
            ), decision.key
        known = set(problem_home().entities)
        lost = (entity_ids(source) & known) - entity_ids(result.config)
        assert not lost, decision.key


def test_clean_dashboard() -> None:
    """Test that nothing happens to a good dashboard."""
    source, home = clean_dashboard(), clean_home()
    result = optimize(source, Checker(source, home, RULES).run(), home, {})
    assert result.config == source
    assert not result.decisions


def test_changes_at_the_same_place() -> None:
    """Test several changes of a list, and of the cards inside of it."""

    def tile(number: int, **more: Any) -> Config:
        return {"type": "tile", "entity": f"light.lamp_{number}", **more}

    stack = {"type": "vertical-stack", "cards": [tile(1, name="x"), tile(2)]}
    source = {"views": [{"cards": [tile(0), stack, tile(3, name="x")]}]}
    path = ("views", 0, "cards")
    result = apply(
        source,
        [
            ((*path, 0), remove_card),
            ((*path, 1, "cards", 0), without("name")),
            ((*path, 1, "cards", 1), remove_card),
            ((*path, 1), lambda card: [card, {"type": "divider"}]),
            ((*path, 2), without("name")),
        ],
    )
    assert result["views"][0]["cards"] == [
        {"type": "vertical-stack", "cards": [tile(1)]},
        {"type": "divider"},
        tile(3),
    ]
    # At a place for a single card, several ones need a frame.
    source = {"views": [{"cards": [{"type": "conditional", "card": tile(0)}]}]}
    result = apply(source, [((*path, 0, "card"), lambda card: [card, tile(1)])])
    inner = result["views"][0]["cards"][0]["card"]
    assert inner == {"type": "vertical-stack", "cards": [tile(0), tile(1)]}
