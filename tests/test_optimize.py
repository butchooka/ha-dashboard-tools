"""Test the new dashboard after a check."""

from typing import Any

from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.convert import Result
from custom_components.dashboard_tools.findings import apply, remove_card, without
from custom_components.dashboard_tools.optimize import optimize
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.walk import checksum, entity_ids, walk

from .builders import (
    FILTER,
    PROBLEM_TEMPLATES,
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
    findings = Checker(source, home, RULES, PROBLEM_TEMPLATES).run()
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
    assert keys == {
        "cleanup",
        "filter_empty",
        "cards_at_once",
        "masonry",
        "history_long",
        "filter_merge",
        "filter_device",
        "filter_fixed_distribution",
        "filter_fixed_threshold",
        "filter_fixed_visibility",
        "filter_fixed_tiles",
        "fixed_color",
    }
    assert result.decisions[0].kind == "cleanup"
    defaults = {decision.kind: decision.default for decision in result.decisions}
    # The layout is a matter of taste, everything else is recommended.
    assert defaults.pop("masonry") == "a"
    assert set(defaults.values()) == {"b"}

    new = result.config
    assert [item["title"] for item in new["views"]] == [
        item["title"] for item in source["views"]
    ]
    home = view(new, "Home")
    assert home["path"] == "home"
    assert not any("color" in card for card in home["cards"])
    assert "vertical" not in home["cards"][1]
    solar = [card["type"] for card in view(new, "Solar")["cards"]]
    assert solar == ["distribution", "distribution", "statistics-graph"]
    plugs = view(new, "Solar")["cards"][0]["entities"]
    assert plugs[8:] == [f"sensor.plug_{n}_power" for n in range(9, 11)]
    first, second = view(new, "Floor plan")["cards"]
    assert "landscape" in first["visibility"][0]["media_query"]
    assert "portrait" in second["visibility"][0]["media_query"]
    # The corrections without a visible effect are also there.
    action = first["config"]["rules"][0]["tap_action"]
    assert action["data"] == {"entity_id": "light.hall_left"}
    network, router = view(new, "Network")["cards"]
    assert network["filter"]["exclude"] == [{"state": "unavailable"}]
    assert "color_0" not in router
    server = view(new, "Server")["cards"]
    assert len(server) == 1
    assert server[0]["sort"] == {"method": "state", "reverse": True}
    devices = view(new, "Devices")["cards"]
    assert [card["type"] for card in devices[:3]] == ["shortcut"] * 3
    assert devices[0]["tap_action"]["navigation_path"].startswith(
        "/config/devices/device/"
    )
    _, windows, sockets = view(new, "Garden")["cards"]
    assert (windows["type"], windows["columns"]) == ("grid", 2)
    assert [card["type"] for card in windows["cards"]] == ["tile"] * 4
    assert windows["cards"][0]["visibility"][0]["state"] == "on"
    assert [card["entity"] for card in sockets["cards"]] == [
        f"switch.socket_{number}" for number in range(6)
    ]
    # Fewer filters, and nothing disappears without a decision
    before = sum(node.type == FILTER for node in walk(source))
    after = sum(node.type == FILTER for node in walk(new))
    assert (before, after) == (14, 4)
    assert result.missing_entities == []


def test_nothing_accepted() -> None:
    """Test that the copy is the same if the user wants to keep everything."""
    source, result = simplify()
    choices = {decision.key: "a" for decision in result.decisions}
    _, result = simplify(choices)
    assert result.config == source
    assert {decision.default for decision in result.decisions} == {"a", "b"}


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
        if decision.kind not in ("cleanup", "masonry"):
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
