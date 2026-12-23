"""Test which entities the filter of an auto-entities card selects."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from custom_components.dashboard_tools.filters import (
    UnsupportedError,
    evaluate,
    filters_of,
    is_moving,
    match,
)
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Area, Device

from .builders import NOW, auto_entities, entity, sensor, snapshot

HOME = snapshot(
    [
        entity(
            "light.kitchen",
            area="kitchen",
            floor="ground",
            device="lamp",
            integration="hue",
            labels=frozenset({"nice"}),
        ),
        entity("light.office", "off", area="office", hidden_by="user"),
        entity(
            "light.gone",
            "unavailable",
            changed=NOW - timedelta(minutes=5),
            category="config",
        ),
        sensor("sensor.power", "120.5", "power", "W", device="lamp"),
        sensor("sensor.battery", "9", "battery", "%"),
        entity("sensor.text", "Ready", "Status text"),
    ],
    {},
    devices={"lamp": Device("lamp", "Kitchen lamp", "Signify", "Bulb")},
    areas={"kitchen": Area("kitchen", "Kitchen"), "office": Area("office", "Office")},
)
HOME.floors["ground"] = "Ground floor"
HOME.labels["nice"] = "Nice things"


_NOT_ON = [name for name in HOME.entities if name != "light.kitchen"]
# Neither "on" nor "unavailable"
_NOT_N = ["light.office", "sensor.battery", "sensor.power", "sensor.text"]


def current(*include: Config, **more: Any) -> list[str]:
    """Return the entities which a card shows at the moment."""
    return evaluate(auto_entities(*include, **more), HOME).current


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"domain": "light"}, ["light.kitchen", "light.office", "light.gone"]),
        ({"entity_id": "light.*en"}, ["light.kitchen"]),
        ({"entity_id": "/^light\\.(k|o)/"}, ["light.kitchen", "light.office"]),
        # The card has no lists for conditions, so nothing matches.
        ({"entity_id": ["sensor.power", "sensor.text"]}, []),
        ({"name": "Status*"}, ["sensor.text"]),
        ({"area": "Kitchen"}, ["light.kitchen"]),
        ({"area": "kitchen"}, ["light.kitchen"]),
        ({"floor": "Ground floor"}, ["light.kitchen"]),
        ({"label": "nice"}, ["light.kitchen"]),
        ({"label": "Nice things"}, ["light.kitchen"]),
        ({"device": "Kitchen lamp"}, ["light.kitchen", "sensor.power"]),
        ({"device_manufacturer": "Signify"}, ["light.kitchen", "sensor.power"]),
        ({"device_model": "Bulb"}, ["light.kitchen", "sensor.power"]),
        ({"integration": "hue"}, ["light.kitchen"]),
        ({"hidden_by": "user"}, ["light.office"]),
        ({"entity_category": "config"}, ["light.gone"]),
        ({"state": "on"}, ["light.kitchen"]),
        ({"state": "> 100"}, ["sensor.power"]),
        ({"state": "<= 9"}, ["sensor.battery"]),
        ({"state 1": "> 5", "state 2": "< 100"}, ["sensor.battery"]),
        ({"attributes": {"device_class": "battery"}}, ["sensor.battery"]),
        ({"attributes": {"device_class": "p*"}, "state": "> 1"}, ["sensor.power"]),
        (
            {"domain": "light", "not": {"area": "office"}},
            ["light.kitchen", "light.gone"],
        ),
        (
            {"or": [{"area": "office"}, {"state": "Ready"}]},
            ["light.office", "sensor.text"],
        ),
        ({"and": [{"domain": "light"}, {"state": "off"}]}, ["light.office"]),
        ({"last_changed": "< 10"}, ["light.gone"]),
        ({"domain": "switch"}, []),
    ],
)
def test_conditions(rule: Config, expected: list[str]) -> None:
    """Test all conditions of the card."""
    assert sorted(current(rule)) == sorted(expected)


def test_what_is_possible() -> None:
    """Test the difference between now and ever."""
    card = auto_entities(
        {"domain": "light", "state": "on"},
        {"entity_id": "sensor.power"},
        exclude=[{"area": "office"}, {"state": "unavailable"}, {"name": "Nothing"}],
    )
    result = evaluate({**card, "entities": ["sun.sun", {"entity": "x.y"}]}, HOME)
    assert result.current == ["sun.sun", "x.y", "light.kitchen", "sensor.power"]
    assert result.possible == [
        "sun.sun",
        "x.y",
        "light.kitchen",
        "light.gone",
        "sensor.power",
    ]
    assert result.excludes[0] == ["light.office"]
    assert result.excludes[2] == []


def test_template() -> None:
    """Test a filter which contains a template."""
    result = evaluate({"filter": {"template": "{{ x }}"}}, HOME)
    assert result.template == "{{ x }}"
    assert not result.possible


def test_unknown_condition() -> None:
    """Test that nothing is claimed about a condition nobody knows."""
    with pytest.raises(UnsupportedError):
        evaluate(auto_entities({"some_future_condition": 1}), HOME)


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ({"domain": "light"}, False),
        ({"domain": "light", "state": "on"}, True),
        ({"not": {"state": "on"}}, True),
        ({"or": [{"domain": "light"}, {"last_changed": "< 5"}]}, True),
        ({"attributes": {"device_class": "power"}}, False),
        ({"attributes": {"battery_level": "< 20"}}, True),
        ({"attributes": {"hvac_action": "heating"}}, True),
        ({"attributes": {"device_class": "power", "source": "x"}}, True),
    ],
)
def test_moving(rule: Config, expected: bool) -> None:
    """Test if the result of a rule changes together with the states."""
    assert is_moving(rule) is expected


@pytest.mark.parametrize(
    ("pattern", "value", "expected"),
    [
        # A regular expression looks for a part, a text with a star for everything.
        ("/act/", "An exact name", True),
        ("exact*", "An exact name", False),
        ("*exact*", "An exact name", True),
        # The first and the last character do not count, even if it is a star.
        ("/exact*", "An exact name", True),
        ("/exact n*m", "An exact name", True),
        ("/exact x*", "An exact name", False),
        # This is "^a.*|.*b$" for the card.
        ("a*|*b", "xb", True),
        # Only numbers can be different.
        ("! on", "on", True),
        ("!= 5", "5.0", False),
        ("> 5", "5.5 W", True),
        ("> 5", "W 6", False),
        (">= 1e2", "120", True),
        ("< -3", "-3.5", True),
        ("= 5", "5.0", True),
        (" > 5", "6", False),
        ("> 5", True, False),
        # Without any conversion
        (5, "5", False),
        (5, 5.0, True),
        (1, True, False),
        (True, True, True),
        (None, None, True),
        ("5", 5, False),
        (["on"], "on", False),
        ("/on/", ["on"], False),
        ("", "", True),
    ],
)
def test_patterns(pattern: Any, value: Any, expected: bool) -> None:
    """Test the comparison, including the surprising parts of the card."""
    assert match(pattern, value) is expected


@pytest.mark.parametrize("pattern", ["$$5", "/[/", "a(*", "< 5 h ago"])
def test_patterns_for_the_card_only(pattern: str) -> None:
    """Test patterns about which nothing is claimed."""
    with pytest.raises(UnsupportedError):
        match(pattern, "on")


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (["> 5", "< 200"], ["sensor.battery", "sensor.power"]),
        ({"and": [{"value": "> 5"}, {"value": "< 100"}]}, ["sensor.battery"]),
        ({"or": ["on", "9"]}, ["light.kitchen", "sensor.battery"]),
        ({"not": {"value": "/n/"}, "ignore_case": True}, _NOT_N),
        ({"operator": "<", "value": 100}, ["sensor.battery"]),
        ({"operator": "!=", "value": "on"}, _NOT_ON),
        ({"operator": "=", "value": "READY", "ignore_case": True}, ["sensor.text"]),
        ({"operator": "~", "value": "on"}, []),
        ({"entity_id": "light.kitchen"}, ["light.kitchen"]),
        ({"entity_id": "light.nobody"}, []),
        ({"value": "o*"}, ["light.kitchen", "light.office"]),
        ({}, []),
    ],
)
def test_state_with_several_parts(state: Any, expected: list[str]) -> None:
    """Test the newer form of the condition for the state."""
    assert sorted(current({"state": state})) == sorted(expected)


def test_details_of_the_registry() -> None:
    """Test everything by which the card also finds an entity."""
    home = snapshot(
        [
            entity(
                "light.a",
                device="lamp",
                integration="hue",
                config_entry="entry_1",
                attributes={"color": {"modes": ["x", "y"]}, "empty": None},
            ),
            entity("light.b", integration="light", registered=False),
            replace(entity("light.c", integration="hue"), has_state=False),
        ],
        {},
        devices={"lamp": Device("lamp", "Ceiling", own_name="Lamp 1")},
    )
    for rule, expected in (
        ({"device": "Lamp 1"}, ["light.a"]),
        ({"device": "Ceiling"}, ["light.a"]),
        ({"integration": "entry_1"}, ["light.a"]),
        ({"integration": "hue"}, ["light.a"]),
        ({"integration": "light"}, []),
        ({"hidden_by": None}, ["light.a"]),
        ({"entity_category": None}, ["light.a"]),
        ({"attributes": {"color:modes:1": "y"}}, ["light.a"]),
        ({"attributes": {"color:modes:7": "y"}}, []),
        ({"attributes": {"empty": None}}, ["light.a"]),
        ({"attributes": {"missing": None}}, []),
        ({"attributes": {"empty:more": None}}, []),
    ):
        assert evaluate(auto_entities(rule), home).current == expected, rule


def test_rows_are_no_filters() -> None:
    """Test that a line between two others does not look for a label."""
    row = {"type": "section", "label": "nice"}
    card = auto_entities(row, {"domain": "sensor"}, exclude=[{"options": {}}])
    assert filters_of(card, "include") == [{"domain": "sensor"}]
    assert filters_of(card, "exclude") == []
    assert len(evaluate(card, HOME).includes) == 1
