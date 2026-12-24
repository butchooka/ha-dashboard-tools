"""Test the checks with a dashboard full of problems, and with a clean one."""

from collections import Counter
from dataclasses import replace
import re
from typing import Any

import pytest

from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.const import Effort, Group
from custom_components.dashboard_tools.findings import Finding
from custom_components.dashboard_tools.rules import Config, Deprecation
from custom_components.dashboard_tools.snapshot import Snapshot
from custom_components.dashboard_tools.walk import checksum

from .builders import (
    MUSHROOM,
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


def check(dashboard: Config, home: Snapshot) -> dict[str, list[Finding]]:
    """Return all findings by their key, and make sure that nothing changes."""
    before = checksum(dashboard)
    findings = Checker(dashboard, home, RULES).run()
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
    "successor": 1,
}


def test_all_problems_are_found() -> None:
    """Test every kind of problem of a grown dashboard."""
    found = check(problem_dashboard(), problem_home())
    assert {key: len(items) for key, items in found.items()} == PROBLEMS
    first = {key: items[0].placeholders for key, items in found.items()}
    assert first["filter_empty"] == {"filter": "entity_id: sensor.*_sum_used"}
    assert first["state_word"] == {"word": "Nicht verfügbar", "state": "unavailable"}
    assert (
        "lamp_0 (light.hall_left / light.hall_right)"
        in (first["mapping_differs"]["elements"])
    )
    assert first["unavailable_hidden"] == {"entities": "Window 4", "states": "on"}
    assert first["device_offline"]["count"] == "26"
    assert first["successor"]["new"] == "Lint-Free-Technology/lovelace-auto-entities"


def test_every_finding_says_what_the_user_needs() -> None:
    """Test place, certainty, and effort of all findings."""
    found = check(problem_dashboard(), problem_home())
    everything = [finding for items in found.values() for finding in items]
    groups = [list(Group).index(finding.group) for finding in everything]
    assert groups == sorted(groups)
    without_place = {finding.key for finding in everything if not finding.places}
    assert without_place == {
        "device_offline",
    }
    for finding in everything:
        # Only what the new dashboard already contains is no work.
        assert bool(finding.decision) == (finding.effort is Effort.NONE), finding.key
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


def test_nothing_before_the_update() -> None:
    """Test that only the installed version matters."""
    dashboard = view(
        {"type": "tile", "entity": "light.kitchen", "vertical": True},
        {"type": "custom:example-card", "entity": "light.kitchen"},
    )
    native = RULES.families["native"]
    later = Deprecation(
        "vertical", "upright", "https://x", frozenset({"tile"}), since="2027.1"
    )
    native = replace(native, deprecated=(later,))
    rules = replace(RULES, families={**RULES.families, "native": native})
    home = home_for(dashboard)
    for version, expected in (
        ("2026.12.3", set()),
        ("2027.1.2", {"deprecated", "custom_cards_states"}),
        # After a month, everybody has seen their cards.
        ("2027.2.0", {"deprecated"}),
    ):
        home.home_assistant = version
        found = {item.key for item in Checker(dashboard, home, rules).run()}
        assert found == expected, version


@pytest.mark.parametrize("version", ["2026.12.3", "2027.1.0"])
def test_home_assistant_converts_these_itself(version: str) -> None:
    """Test old keys of tiles and badges, which need nobody to change them."""
    dashboard = view(
        {
            "type": "tile",
            "entity": "light.kitchen",
            "name": "Lamp",
            "hide_state": False,
            "state_content": ["state", "last_changed"],
        },
        badges=[{"type": "entity", "entity": "switch.pump", "show_name": True}],
    )
    home = home_for(dashboard)
    home.home_assistant = version
    assert check(dashboard, home) == {}


def test_card_which_does_not_know_the_new_key() -> None:
    """Test that nobody gets a suggestion which breaks the installed card."""
    action = {"service": "floorplan.text_set", "service_data": "x"}
    dashboard = view(
        {
            "type": "custom:floorplan-card",
            "config": {"rules": [{"state_action": action}]},
        }
    )
    home = home_for(dashboard)
    for version, expected in (
        (None, False),
        ("v1.1.5", False),
        ("v1.1.6", True),
        ("1.2.0", True),
    ):
        home.versions = {}
        if version:
            home.versions["experiencelovelace/ha-floorplan"] = version
        assert ("deprecated" in check(dashboard, home)) is expected, version

    dashboard = view(
        {
            "type": "custom:mushroom-template-card",
            "entity": "light.kitchen",
            "icon_color": "red",
        }
    )
    home = home_for(dashboard)
    for version, expected in (("4.4.0", False), (MUSHROOM.checked_version, True)):
        home.versions = {"piitaya/lovelace-mushroom": version}
        assert ("deprecated" in check(dashboard, home)) is expected, version


def test_new_versions_are_not_judged() -> None:
    """Test that unknown keys are only reported if the rules fit."""
    dashboard = view({"type": "tile", "entity": "light.kitchen", "some_new_key": 1})
    home = home_for(dashboard)
    assert "unknown_key" in check(dashboard, home)
    home.home_assistant = "2099.1.0"
    assert "unknown_key" not in check(dashboard, home)


def test_custom_cards_with_known_versions() -> None:
    """Test the same for cards of other projects."""
    card = {"type": "custom:mushroom-light-card", "entity": "light.kitchen", "new": 1}
    dashboard = view(card)
    home = home_for(dashboard)
    home.versions["piitaya/lovelace-mushroom"] = MUSHROOM.checked_version
    assert "unknown_key" in check(dashboard, home)
    home.versions["piitaya/lovelace-mushroom"] = MUSHROOM.below_version
    assert "unknown_key" not in check(dashboard, home)

    dashboard = view(auto_entities({"domain": "light"}, some_new_key=1))
    home = home_for(dashboard)
    checked = str(RULES.cards["custom:auto-entities"].checked)
    for repository, version, known in (
        ("thomasloven/lovelace-auto-entities", "1.16.1", True),
        ("lint-free-technology/lovelace-auto-entities", checked, True),
        ("lint-free-technology/lovelace-auto-entities", "99.0.0", False),
    ):
        home.versions = {repository: version}
        assert ("unknown_key" in check(dashboard, home)) is known, version


def test_filters_without_a_match() -> None:
    """Test that nobody deletes a rule which can find something later."""
    rules = [
        {"entity_id": "switch.old_*"},
        # These find something as soon as somebody turns on the heating,
        {"domain": "climate", "attributes": {"hvac_action": "heating"}},
        # enables the entity,
        {"entity_id": "switch.disabled"},
        # or as soon as there is a thunderstorm.
        {"domain": "geo_location"},
    ]
    more = [entity("climate.kitchen", "heat"), entity("switch.disabled")]
    more[1] = replace(more[1], has_state=False)
    for rule in rules[1:]:
        dashboard = view(auto_entities(rule))
        found = check(dashboard, home_for(dashboard, *more))
        assert "filter_empty" not in found, rule
        assert "filter_rule_empty" not in found, rule
    dashboard = view(auto_entities(*rules, {"domain": "light"}))
    (finding,) = check(dashboard, home_for(dashboard, *more))["filter_rule_empty"]
    assert finding.placeholders == {"filter": "entity_id: switch.old_*"}
    # The user has to decide if it was meant for later.
    assert not finding.edits

    dashboard = view(auto_entities(rules[0], **{"else": {"type": "markdown"}}))
    (finding,) = check(dashboard, home_for(dashboard, *more))["filter_empty"]
    assert finding.after == [{"type": "markdown"}]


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


def test_archived_projects() -> None:
    """Test a card which does not get any updates."""
    card = {"type": "custom:mini-graph-card", "entities": ["sensor.outdoor"]}
    dashboard = view(card)
    for archived in (False, True):
        rule = replace(RULES.cards["custom:mini-graph-card"], archived=archived)
        rules = replace(RULES, cards={"custom:mini-graph-card": rule})
        findings = Checker(dashboard, home_for(dashboard), rules).run()
        found = [item.source for item in findings if item.key == "orphaned"]
        source = "https://github.com/kalkih/mini-graph-card"
        assert found == ([source] if archived else [])


def test_state_words_are_only_technical_states() -> None:
    """Test the list with translations."""
    states = Counter(RULES.state_words.values())
    assert {"unavailable", "unknown", "on", "off"} <= set(states)
    assert all(re.fullmatch(r"[a-z_]+", state) for state in states)
