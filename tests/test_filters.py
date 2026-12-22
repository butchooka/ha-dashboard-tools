"""Test which entities the filter of an auto-entities card selects."""

from datetime import timedelta
from typing import Any

import pytest

from custom_components.dashboard_tools.filters import (
    UnsupportedError,
    evaluate,
    is_moving,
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
    ],
)
def test_moving(rule: Config, expected: bool) -> None:
    """Test if the result of a rule changes together with the states."""
    assert is_moving(rule) is expected
