"""Test badges, chips, and other small buttons."""

from typing import Any

import pytest

from custom_components.dashboard_tools.colors import color_template, plain_color
from custom_components.dashboard_tools.neutral import Written
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.small import (
    MORE_INFO,
    NOTHING,
    READ,
    WRITE,
    WRITE_VIEW_BADGE,
    read_view_badge,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from .builders import RULES, entity, sensor, snapshot
from .test_convert import board, cards_of, convert, tile

TOGGLE = {"action": "toggle"}
OPEN = [{"condition": "state", "entity": "binary_sensor.door", "state": "on"}]
HOME = snapshot(
    [
        sensor("sensor.outdoor", "12.3", "temperature", "°C"),
        entity("light.kitchen", icon="mdi:lightbulb"),
        entity("weather.home", "sunny"),
    ],
    {},
)


def write(config: Config, source: str, target: str) -> Written:
    """Convert a single element."""
    return WRITE[target](READ[source](config), HOME)


# The same thing in all families
SAME = [
    {
        "native": {"type": "entity", "entity": "sensor.outdoor"},
        "mushroom": {
            "type": "entity",
            "entity": "sensor.outdoor",
            "tap_action": NOTHING,
        },
        "bubble": {
            "entity": "sensor.outdoor",
            "state_content": ["state"],
            "state_background": False,
            "tap_action": NOTHING,
        },
    },
    {
        # Tapping it opens the dialog of the entity.
        "native": {
            "type": "entity",
            "entity": "light.kitchen",
            "tap_action": MORE_INFO,
        },
        "mushroom": {"type": "entity", "entity": "light.kitchen"},
        "bubble": {"entity": "light.kitchen", "state_content": ["state"]},
    },
    {
        "native": {
            "type": "entity",
            "entity": "light.kitchen",
            "icon": "mdi:lamp",
            "show_state": False,
            "tap_action": TOGGLE,
            "hold_action": MORE_INFO,
        },
        "mushroom": {
            "type": "entity",
            "entity": "light.kitchen",
            "icon": "mdi:lamp",
            "content_info": "none",
            "tap_action": TOGGLE,
            "hold_action": MORE_INFO,
        },
        "bubble": {
            "entity": "light.kitchen",
            "icon": "mdi:lamp",
            "tap_action": TOGGLE,
            "hold_action": MORE_INFO,
        },
    },
    {
        "native": {
            "type": "entity",
            "entity": "light.kitchen",
            "state_content": "last_changed",
            "tap_action": MORE_INFO,
        },
        "mushroom": {
            "type": "entity",
            "entity": "light.kitchen",
            "content_info": "last-changed",
        },
        "bubble": {"entity": "light.kitchen", "state_content": ["last-changed"]},
    },
    {
        "native": {
            "type": "entity",
            "entity": "light.kitchen",
            "state_content": "name",
            "tap_action": MORE_INFO,
        },
        "mushroom": {
            "type": "entity",
            "entity": "light.kitchen",
            "content_info": "name",
        },
        "bubble": {"entity": "light.kitchen", "show_name": True},
    },
    {
        "native": {
            "type": "button",
            "text": "Off",
            "icon": "mdi:power",
            "tap_action": TOGGLE,
        },
        "mushroom": {
            "type": "template",
            "content": "Off",
            "icon": "mdi:power",
            "tap_action": TOGGLE,
        },
        "bubble": {
            "name": "Off",
            "icon": "mdi:power",
            "show_name": True,
            "state_background": False,
            "tap_action": TOGGLE,
        },
    },
    {
        "native": {
            "type": "entity",
            "entity": "light.kitchen",
            "tap_action": MORE_INFO,
            "visibility": OPEN,
        },
        "mushroom": {
            "type": "conditional",
            "conditions": OPEN,
            "chip": {"type": "entity", "entity": "light.kitchen"},
        },
        "bubble": {
            "entity": "light.kitchen",
            "state_content": ["state"],
            "visibility": OPEN,
        },
    },
]


@pytest.mark.parametrize("source", READ)
@pytest.mark.parametrize("target", READ)
@pytest.mark.parametrize("same", SAME)
def test_same(same: dict[str, Config], source: str, target: str) -> None:
    """Test all ways between the families."""
    result = write(same[source], source, target)
    assert result.config == same[target]
    assert not result.lost
    assert not result.changed


@pytest.mark.parametrize(
    ("chip", "target", "expected"),
    [
        (
            {
                "type": "weather",
                "entity": "weather.home",
                "show_temperature": True,
                "show_conditions": True,
            },
            "native",
            {
                "type": "entity",
                "entity": "weather.home",
                "state_content": ["state", "temperature"],
                "tap_action": MORE_INFO,
            },
        ),
        (
            {"type": "action", "icon": "mdi:home", "tap_action": TOGGLE},
            "native",
            {"type": "button", "icon": "mdi:home", "tap_action": TOGGLE},
        ),
        (
            {
                "type": "conditional",
                "conditions": [{"entity": "binary_sensor.door", "state": "on"}],
                "chip": {"type": "light", "entity": "light.kitchen"},
            },
            "bubble",
            {
                "entity": "light.kitchen",
                "state_content": ["state"],
                "visibility": OPEN,
            },
        ),
        (
            {"type": "template", "content": "{{ now().hour }}", "icon": "mdi:clock"},
            "bubble",
            {
                "name": "{{ now().hour }}",
                "icon": "mdi:clock",
                "show_name": True,
                "state_background": False,
            },
        ),
        (
            {
                "type": "template",
                "entity": "sensor.outdoor",
                "content": "{{ states(entity, with_unit=True) }}",
            },
            "native",
            {"type": "entity", "entity": "sensor.outdoor", "tap_action": MORE_INFO},
        ),
    ],
)
def test_chips(chip: Config, target: str, expected: Config) -> None:
    """Test special chips."""
    result = write(chip, "mushroom", target)
    assert result.config == expected
    assert not result.lost


@pytest.mark.parametrize(
    ("config", "source", "target", "lost", "changed"),
    [
        ({"type": "back"}, "mushroom", "native", ["chip: back"], []),
        (
            {"type": "template", "content": "{{ x }}"},
            "mushroom",
            "native",
            ["template"],
            [],
        ),
        (
            {"entity": "select.x", "sub_button_type": "select"},
            "bubble",
            "native",
            ["select"],
            [],
        ),
        (
            {
                "type": "entity",
                "entity": "x.y",
                "state_content": ["state", "brightness"],
            },
            "native",
            "mushroom",
            ["content"],
            [],
        ),
        (
            {"type": "entity", "entity": "x.y", "color": "red"},
            "native",
            "bubble",
            [],
            ["color"],
        ),
        (
            {"type": "entity", "entity": "x.y", "use_entity_picture": True},
            "mushroom",
            "bubble",
            [],
            [],
        ),
    ],
)
def test_what_is_missing(
    config: Config, source: str, target: str, lost: list[str], changed: list[str]
) -> None:
    """Test that nothing disappears silently."""
    item = READ[source](config)
    result = WRITE[target](item, HOME)
    assert result.lost == lost
    assert result.changed == changed
    if "use_entity_picture" in config:
        assert item.dropped == ["use_entity_picture"]


def test_unknown_keys() -> None:
    """Test that these are reported."""
    for read in READ.values():
        assert read({"entity": "x.y", "colour": "red"}).unknown == ["colour"]


def test_old_keys_of_bubble() -> None:
    """Test how older versions of the card chose the content."""
    old = {
        "entity": "light.kitchen",
        "show_state": True,
        "show_attribute": True,
        "attribute": "brightness",
        "show_last_changed": True,
    }
    result = write(old, "bubble", "native").config
    assert result["state_content"] == ["state", "brightness", "last_changed"]


@pytest.mark.parametrize("target", ["native", "mushroom", "bubble"])
def test_view_badges(target: str) -> None:
    """Test the badge with templates."""
    badge = {
        "type": "custom:mushroom-template-badge",
        "entity": "sensor.outdoor",
        "content": "{{ states(entity, with_unit=True) }}",
        "label": "Outside",
        "color": "blue",
        "tap_action": MORE_INFO,
    }
    item = read_view_badge(badge, RULES)
    assert item is not None
    assert not item.unknown
    result = WRITE_VIEW_BADGE[target](item, HOME).config
    assert result["entity"] == "sensor.outdoor"
    assert "Outside" in result.values()
    if target == "mushroom":
        assert result == badge
    else:
        assert result["show_name"] is True
        assert "tap_action" not in result
    # A special badge
    assert read_view_badge({"type": "entity-filter", "entities": []}, RULES) is None


# In a dashboard


def row(*chips: Config, **more: Any) -> Config:
    """Return a card with chips."""
    return {"type": "custom:mushroom-chips-card", "chips": list(chips), **more}


def test_row_with_templates() -> None:
    """Test the decision for a row that only Mushroom can show."""
    card = row(
        {"type": "template", "content": "{{ now().hour }}"},
        {"type": "entity", "entity": "sensor.outdoor"},
        {"type": "spacer"},
        alignment="center",
        grid_options={"columns": "full"},
    )
    result = convert(board(card), "native")
    (decision,) = result.decisions
    assert decision.key == "template_custom_mushroom_chips_card"
    assert cards_of(result) == [card]
    # Templates are no problem here.
    result = convert(board(card), "bubble")
    assert not result.decisions
    (new,) = cards_of(result)
    assert new["grid_options"] == {"columns": "full"}
    (group,) = new["sub_button"]["bottom"]
    assert group["justify_content"] == "center"
    assert [button.get("entity") for button in group["group"]] == [
        None,
        "sensor.outdoor",
    ]
    (back,) = cards_of(convert(result.config, "mushroom"))
    assert back["alignment"] == "center"
    assert len(back["chips"]) == 2


def test_small_buttons_inside_of_a_card() -> None:
    """Test the additional buttons which only Bubble Card has."""
    card = {
        "type": "custom:bubble-card",
        "card_type": "button",
        "entity": "light.living_room",
        "sub_button": [
            # Only opens the same dialog as the card
            {"name": "More", "icon": "mdi:chevron-right"},
            {"entity": "sensor.outdoor", "show_state": True},
            # A control which the native card has, too
            {"sub_button_type": "slider", "always_visible": True},
        ],
    }
    result = convert(board(card), "native")
    (decision,) = result.decisions
    assert decision.key == "partly_buttons"
    assert [option.key for option in decision.options] == [
        "without",
        "extra",
        "original",
    ]
    new, buttons = cards_of(convert(board(card), "native", {decision.key: "b"}))
    assert new["type"] == "tile"
    assert new["features"] == [{"type": "light-brightness"}]
    assert buttons["type"] == "heading"
    assert [badge["entity"] for badge in buttons["badges"]] == ["sensor.outdoor"]
    del card["sub_button"][1]
    result = convert(board(card), "native")
    assert not result.decisions
    assert cards_of(result) == [
        tile("light.living_room", "light-brightness", hide_state=True)
    ]


def test_conditions_for_the_own_entity() -> None:
    """Test conditions which mean the entity of their card without naming it."""
    visibility = [
        {"condition": "state", "state_not": "0"},
        {
            "condition": "or",
            "conditions": [
                {"condition": "numeric_state", "above": 5},
                {"condition": "state", "entity": "light.kitchen", "state": "on"},
                {"condition": "screen", "media_query": "print"},
            ],
        },
        {"state": "on"},
    ]
    outdoor = {"entity": "sensor.outdoor"}
    expected = [
        {"condition": "state", **outdoor, "state_not": "0"},
        {
            "condition": "or",
            "conditions": [
                {"condition": "numeric_state", **outdoor, "above": 5},
                *visibility[1]["conditions"][1:],
            ],
        },
        {"condition": "state", **outdoor, "state": "on"},
    ]
    badge = {"type": "entity", **outdoor, "visibility": visibility}
    assert write(badge, "native", "bubble").config["visibility"] == expected
    assert write(badge, "native", "mushroom").config["conditions"] == expected
    # The same for a card, for example if a small button becomes a second one
    (card,) = cards_of(
        convert(board(tile("sensor.outdoor", visibility=visibility)), "bubble")
    )
    assert card["visibility"] == expected
    # Without an entity, there is nothing to add.
    badge = {"type": "button", "visibility": visibility}
    assert write(badge, "native", "bubble").config["visibility"] == visibility


@pytest.mark.parametrize(
    ("entity_id", "state", "active"),
    [
        ("switch.pump", "on", True),
        ("switch.pump", "off", False),
        ("switch.pump", "unavailable", False),
        ("sensor.outdoor", "12.3", True),
        ("sensor.outdoor", "unknown", False),
        ("cover.blind", "open", True),
        ("cover.blind", "closed", False),
        ("lock.door", "locked", False),
        ("scene.evening", "unknown", True),
        ("scene.evening", "unavailable", False),
    ],
)
async def test_colors(
    hass: HomeAssistant, entity_id: str, state: str, active: bool
) -> None:
    """Test that a template card is gray at the same time as a tile."""
    hass.states.async_set(entity_id, state)
    domain = entity_id.partition(".")[0]
    for color, expected in ((None, "blue"), ("red", "red"), ("#ff8800", "#ff8800")):
        template = color_template(color, domain)
        result = Template(template, hass).async_render(
            {"entity": entity_id}, parse_result=False
        )
        assert result == (expected if active else "")
        assert plain_color(template) == color


def test_other_colors() -> None:
    """Test colors which stay as they are."""
    own = "{{ 'red' if is_state('sun.sun', 'above_horizon') }}"
    for color in ("blue", own):
        assert color_template(color, "light") == color
        assert plain_color(color) == color
