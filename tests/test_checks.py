"""Test the checks with a dashboard full of problems, and with a clean one."""

from collections import Counter
from copy import deepcopy
from dataclasses import replace
import re
from typing import Any

import pytest

from custom_components.dashboard_tools.checks import Checker, to_sections
from custom_components.dashboard_tools.const import Certainty, Effort, Group
from custom_components.dashboard_tools.findings import Finding
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Resource, Snapshot
from custom_components.dashboard_tools.walk import checksum

from .builders import (
    PROBLEM_TEMPLATES,
    RULES,
    auto_entities,
    clean_dashboard,
    clean_home,
    entity,
    problem_dashboard,
    problem_home,
    sensor,
    snapshot,
)


def check(
    dashboard: Config, home: Snapshot, templates: dict[str, Any] | None = None
) -> dict[str, list[Finding]]:
    """Return all findings by their key, and make sure that nothing changes."""
    before = checksum(dashboard)
    findings = Checker(dashboard, home, RULES, templates or {}).run()
    assert checksum(dashboard) == before
    result: dict[str, list[Finding]] = {}
    for finding in findings:
        result.setdefault(finding.key, []).append(finding)
    return result


def view(*cards: Config, **more: Any) -> Config:
    """Return a dashboard with one modern view."""
    section = {"type": "grid", "cards": list(cards)}
    content = {"title": "Home", "path": "home", "type": "sections", **more}
    return {"views": [{**content, "sections": [section]}]}


PROBLEMS = {
    # Errors
    "filter_empty": 1,
    "state_word": 1,
    "unknown_key": 1,
    "cards_at_once": 1,
    "mapping_differs": 1,
    "unavailable_hidden": 2,
    "same_name": 1,
    "device_offline": 1,
    # Future
    "deprecated": 1,
    "deprecated_later": 2,
    "successor": 1,
    "custom_cards_states": 1,
    "masonry": 1,
    # Load
    "template_load_time": 1,
    "history_long": 1,
    "filter_load": 1,
    "resource_large": 1,
    "resource_unused_integration": 1,
    # Simplifications
    "filter_merge": 1,
    "filter_device": 3,
    "filter_fixed_distribution": 2,
    "filter_fixed_threshold": 1,
    "filter_fixed_visibility": 1,
    "filter_fixed_tiles": 1,
    "exclude_useless": 1,
    "single_use_integration": 1,
    "fixed_color": 1,
    "defaults": 1,
    "empty_values": 1,
    "no_path": 1,
}


def test_all_problems_are_found() -> None:
    """Test every kind of problem of a grown dashboard."""
    found = check(problem_dashboard(), problem_home(), PROBLEM_TEMPLATES)
    assert {key: len(items) for key, items in found.items()} == PROBLEMS
    first = {key: items[0].placeholders for key, items in found.items()}
    assert first["filter_empty"] == {"filter": "entity_id: sensor.*_sum_used"}
    assert first["state_word"] == {"word": "Nicht verfügbar", "state": "unavailable"}
    assert (
        "lamp_0 (light.office_shelf / light.office_desk)"
        in (first["mapping_differs"]["elements"])
    )
    assert first["unavailable_hidden"] == {"entities": "Window 5", "states": "on"}
    assert first["device_offline"]["count"] == "32"
    assert first["successor"]["new"] == "Lint-Free-Technology/lovelace-auto-entities"
    assert first["template_load_time"]["count"] == "426"
    # 426 entities with 0.2 changes per minute, and once per minute for the time
    assert first["template_load_time"]["rate"] == "86"
    assert first["filter_load"]["count"] == "14"
    assert first["empty_values"]["count"] == "22"


def test_every_finding_says_what_the_user_needs() -> None:
    """Test place, certainty, and effort of all findings."""
    found = check(problem_dashboard(), problem_home(), PROBLEM_TEMPLATES)
    everything = [finding for items in found.values() for finding in items]
    groups = [list(Group).index(finding.group) for finding in everything]
    assert groups == sorted(groups)
    without_place = {finding.key for finding in everything if not finding.places}
    assert without_place == {
        "device_offline",
        "custom_cards_states",
        "resource_large",
        "resource_unused_integration",
    }
    for finding in everything:
        # Only what the new dashboard already contains is no work.
        assert bool(finding.edits) == (finding.effort is Effort.NONE), finding.key
        assert bool(finding.edits) == bool(finding.decision), finding.key
        if finding.key.startswith("deprecated") or finding.key == "successor":
            assert finding.source


def test_no_false_alarms() -> None:
    """Test a dashboard with nothing to improve."""
    assert check(clean_dashboard(), clean_home()) == {}


# Single checks


def home_for(dashboard: Config, *more: Any, **details: Any) -> Snapshot:
    """Return a home with some entities."""
    return snapshot(
        [
            entity("light.kitchen", icon="mdi:lightbulb"),
            entity("switch.pump", "off"),
            sensor("sensor.outdoor", "12", "temperature", "°C"),
            *more,
        ],
        dashboard,
        **details,
    )


def test_missing_entities() -> None:
    """Test single cards, lists, and templates."""
    dashboard = view(
        {"type": "tile", "entity": "light.gone"},
        {"type": "entities", "entities": ["light.kitchen", "switch.gone"]},
        {"type": "markdown", "content": "{{ states('sensor.gone') }} {{ light.name }}"},
        # Neither an entity nor a known domain
        {"type": "picture", "image": "/local/light.png"},
        {"type": "markdown", "content": "example.com"},
    )
    found = check(dashboard, home_for(dashboard))["entity_missing"]
    assert [item.placeholders["entity"] for item in found] == [
        "light.gone",
        "sensor.gone",
        "switch.gone",
    ]
    light, sensor_, switch = found
    assert light.after == []
    assert switch.after == [{"type": "entities", "entities": ["light.kitchen"]}]
    assert sensor_.decision is None


def test_actions_with_old_names() -> None:
    """Test that they are found everywhere, but not in cards with other actions."""
    old = {"action": "call-service", "service": "light.toggle"}
    dashboard = view(
        {"type": "tile", "entity": "light.kitchen", "tap_action": old},
        {
            "type": "entities",
            "entities": [{"entity": "switch.pump", "tap_action": old}],
        },
        {"type": "custom:floorplan-card", "config": {"tap_action": old}},
    )
    found = check(dashboard, home_for(dashboard))["deprecated"]
    assert {item.placeholders["key"]: item.placeholders["count"] for item in found} == {
        "service": "2"
    }
    (change,) = {id(change): change for _, change in found[0].edits}.values()
    (new,) = change(dashboard["views"][0]["sections"][0]["cards"][0])
    assert new["tap_action"] == {
        "action": "perform-action",
        "perform_action": "light.toggle",
    }


@pytest.mark.parametrize("version", ["2026.12.3", "2027.1.0"])
def test_next_version(version: str) -> None:
    """Test keys which will be replaced soon."""
    dashboard = view({"type": "tile", "entity": "light.kitchen", "name": "Lamp"})
    home = home_for(dashboard)
    home.home_assistant = version
    found = check(dashboard, home)
    if version == "2026.12.3":
        (item,) = found["deprecated_later"]
        assert item.placeholders == {
            "key": "name",
            "use": "primary",
            "version": "2027.1",
            "count": "1",
        }
        assert item.effort is Effort.LOW
    else:
        (item,) = found["deprecated"]
        assert item.placeholders["use"] == "primary"
        ((_, change),) = item.edits
        assert change({"type": "tile", "name": "Lamp"}) == [
            {"type": "tile", "primary": "Lamp"}
        ]


def test_new_versions_are_not_judged() -> None:
    """Test that unknown keys are only reported if the rules fit."""
    dashboard = view({"type": "tile", "entity": "light.kitchen", "some_new_key": 1})
    home = home_for(dashboard)
    assert "unknown_key" in check(dashboard, home)
    home.home_assistant = "2027.6.0"
    assert "unknown_key" not in check(dashboard, home)


def test_custom_cards_with_known_versions() -> None:
    """Test the same for cards of other projects."""
    card = {"type": "custom:mushroom-light-card", "entity": "light.kitchen", "new": 1}
    dashboard = view(card)
    home = home_for(dashboard)
    home.versions["piitaya/lovelace-mushroom"] = "5.5.0"
    assert "unknown_key" in check(dashboard, home)
    home.versions["piitaya/lovelace-mushroom"] = "7.0.0"
    assert "unknown_key" not in check(dashboard, home)

    dashboard = view(auto_entities({"domain": "light"}, some_new_key=1))
    home = home_for(dashboard)
    for repository, version, known in (
        ("thomasloven/lovelace-auto-entities", "1.16.1", True),
        ("lint-free-technology/lovelace-auto-entities", "2.9.1", True),
        ("lint-free-technology/lovelace-auto-entities", "2.10.0", False),
    ):
        home.versions = {repository: version}
        assert ("unknown_key" in check(dashboard, home)) is known, version


def test_defaults_and_repeated_values() -> None:
    """Test entries without any effect."""
    dashboard = view(
        {
            "type": "tile",
            "entity": "light.kitchen",
            "vertical": False,
            "icon": "mdi:lightbulb",
            "name": "Kitchen",
        },
        # A zero is not the same as false, and another name has a reason.
        {"type": "tile", "entity": "switch.pump", "vertical": 0, "name": "Garden"},
    )
    found = check(dashboard, home_for(dashboard))
    assert found["defaults"][0].placeholders == {"count": "1", "keys": "vertical"}
    assert found["same_as_entity"][0].placeholders == {
        "count": "2",
        "keys": "icon, name",
    }


def test_resources() -> None:
    """Test files which are not needed."""
    dashboard = view(
        {"type": "custom:example-card", "entity": "light.kitchen"},
        {"type": "tile", "entity": "light.kitchen", "card_mod": {"style": "x"}},
    )
    home = home_for(dashboard)
    home.used_keys = frozenset({"card_mod"})
    home.resources = [
        Resource(
            "/hacsfiles/example/example-card.js?tag=1", 10, frozenset({"example-card"})
        ),
        Resource("/local/example-card.js", 10, frozenset({"example-card"})),
        Resource("/hacsfiles/other/other.js", 4_200, frozenset({"other-card"})),
        Resource(
            "/hacsfiles/lovelace-card-mod/card-mod.js", 10, frozenset({"card-mod"})
        ),
        Resource("/hacsfiles/unknown/bundle.js"),
    ]
    found = check(dashboard, home)
    assert found["resource_twice"][0].placeholders["file"] == "/local/example-card.js"
    (unused,) = found["resource_unused"]
    assert unused.placeholders == {"file": "/hacsfiles/other/other.js", "size": "4"}
    assert unused.certainty is Certainty.LIKELY


def test_similar_filters() -> None:
    """Test that a merged filter keeps everything else."""
    options = {"type": "tile", "tap_action": {"action": "toggle"}}
    cards = [
        auto_entities(
            {
                "domain": "switch",
                "state": state,
                "options": {**options, "color": color},
            },
            card={"type": "grid", "title": title, "columns": 2},
        )
        for state, color, title in (("on", "green", "On"), ("off", "red", "Off"))
    ]
    dashboard = view(*cards)
    (finding,) = check(dashboard, home_for(dashboard))["filter_merge"]
    assert finding.after == [
        auto_entities(
            {"domain": "switch", "options": options},
            card={"type": "grid", "columns": 2},
            # "on" was the first one, too.
            sort={"method": "state", "reverse": True},
        )
    ]
    assert len(finding.edits) == 2
    # The same entities, but not because of their state
    for card in cards:
        del card["filter"]["include"][0]["state"]
    assert "filter_merge" not in check(dashboard, home_for(dashboard))


def test_filters_with_a_template_are_left_alone() -> None:
    """Test a filter whose result nobody can predict."""
    card = {
        "type": "custom:auto-entities",
        "card": {"type": "entities"},
        "filter": {"template": "{{ ['light.kitchen'] }}"},
    }
    dashboard = view(card)
    found = check(dashboard, home_for(dashboard))
    assert not any(key.startswith("filter") for key in found)


def test_paths() -> None:
    """Test that the new addresses are different."""
    dashboard = {
        "views": [{"title": "Küche"}, {"title": "Küche"}, {"path": "kuche"}, {}]
    }
    (finding,) = check(dashboard, home_for(dashboard))["no_path"]
    paths = [change({})[0]["path"] for _, change in finding.edits]
    assert paths == ["kuche-2", "kuche-3", "view-4"]


def test_duplicates() -> None:
    """Test that only complete copies count, and no headings."""
    card = {"type": "tile", "entity": "light.kitchen"}
    heading = {"type": "heading", "heading": "Lights"}
    dashboard = view(heading, card, heading, deepcopy(card), {**card, "color": "red"})
    found = check(dashboard, home_for(dashboard))
    assert len(found["duplicate_card"]) == 1


def test_sections() -> None:
    """Test the new layout."""
    small = {"type": "tile", "entity": "light.kitchen"}
    large = {"type": "map", "entities": []}
    heading = {"type": "heading", "heading": "More"}
    old = {"title": "Home", "cards": [small, small, large, small, heading, small]}
    (new,) = to_sections(old)
    assert new["title"] == "Home"
    assert new["type"] == "sections"
    assert [[card["type"] for card in item["cards"]] for item in new["sections"]] == [
        ["tile", "tile"],
        ["map"],
        ["tile"],
        ["heading", "tile"],
    ]
    assert new["sections"][1]["cards"][0]["grid_options"] == {"columns": "full"}


def test_archived_projects() -> None:
    """Test a card which does not get any updates."""
    card = {"type": "custom:mini-graph-card", "entities": ["sensor.outdoor"]}
    dashboard = view(card)
    assert "orphaned" not in check(dashboard, home_for(dashboard))
    rule = replace(RULES.cards["custom:mini-graph-card"], archived=True)
    rules = replace(RULES, cards={"custom:mini-graph-card": rule})
    findings = Checker(dashboard, home_for(dashboard), rules, {}).run()
    (finding,) = [item for item in findings if item.key == "orphaned"]
    assert finding.source == "https://github.com/kalkih/mini-graph-card"


def test_state_words_are_only_technical_states() -> None:
    """Test the list with translations."""
    states = Counter(RULES.state_words.values())
    assert {"unavailable", "unknown", "on", "off"} <= set(states)
    assert all(re.fullmatch(r"[a-z_]+", state) for state in states)
