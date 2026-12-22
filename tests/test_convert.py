"""Test the conversion between the families of cards."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest

from custom_components.dashboard_tools.convert import Converter, Result
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Area, Snapshot
from custom_components.dashboard_tools.walk import checksum, entity_ids, walk

from .builders import RULES, auto_entities, entity, sensor, snapshot

NAVIGATE = {"action": "navigate", "navigation_path": "/old/kitchen"}
TOGGLE = {"action": "toggle"}
MORE_INFO = {"action": "more-info"}

HOME = [
    entity(
        "light.living_room",
        attributes={"supported_color_modes": ["color_temp"]},
        icon="mdi:lightbulb",
    ),
    entity("cover.living_room", "open"),
    entity(
        "climate.living_room",
        "heat",
        attributes={"hvac_modes": ["off", "heat", "auto"]},
    ),
    entity("media_player.tv", "playing"),
    entity("fan.bedroom"),
    entity("vacuum.robot", "docked"),
    entity("lock.front_door", "locked"),
    entity("alarm_control_panel.house", "disarmed"),
    entity("number.target", "5"),
    entity("select.mode", "a", attributes={"options": ["a", "b"]}),
    entity("update.router", "off"),
    entity("person.example", "home"),
    entity("switch.pump", "off", icon="mdi:toggle-switch"),
    entity("binary_sensor.door", "off"),
    entity("script.good_night", "off"),
    sensor("sensor.outdoor", "12.3", "temperature", "°C", icon="mdi:thermometer"),
    sensor("sensor.kitchen_temperature", "21", "temperature", "°C", area="kitchen"),
    sensor("sensor.kitchen_humidity", "48", "humidity", "%", area="kitchen"),
    entity("light.kitchen", "off", area="kitchen"),
    entity("switch.kettle", "off", area="kitchen"),
    entity("sensor.kitchen_signal", "-60", area="kitchen", category="diagnostic"),
]
AREAS = {
    "kitchen": Area(
        "kitchen",
        "Kitchen",
        icon="mdi:fridge",
        temperature="sensor.kitchen_temperature",
        humidity="sensor.kitchen_humidity",
    )
}


def tile(entity_id: str, *features: str | Config, **more: Any) -> Config:
    """Return a tile with some controls."""
    card = {"type": "tile", "entity": entity_id, **more}
    if features:
        card["features"] = [
            {"type": item} if isinstance(item, str) else item for item in features
        ]
    return card


def board(*cards: Config, **view: Any) -> Config:
    """Return a dashboard with one section."""
    section = {"type": "grid", "cards": list(cards)}
    content = {"type": "sections", "sections": [section], **view}
    return {"views": [{"title": "Home", "path": "home", **content}]}


def home(source: Config) -> Snapshot:
    """Return the state of the example home."""
    return snapshot(HOME, source, areas=AREAS)


def convert(
    source: Config, family: str, choices: dict[str, str] | None = None
) -> Result:
    """Convert a dashboard, and make sure that the original stays the same."""
    before = checksum(source)
    converter = Converter(
        RULES,
        family,
        home(source),
        choices or {},
        source_path="old",
        target_path="new",
    )
    result = converter.run(source)
    assert checksum(source) == before
    return result


def cards_of(result: Result | Config, view: int = 0) -> list[Config]:
    """Return the cards of a view with one section."""
    config = result if isinstance(result, dict) else result.config
    return config["views"][view]["sections"][0]["cards"]


def convert_card(
    card: Config, family: str, choices: dict[str, str] | None = None
) -> list[Config]:
    """Convert a single card."""
    return cards_of(convert(board(card), family, choices))


# Entities, names, and actions

TILES = [
    tile(
        "light.living_room",
        "light-brightness",
        "light-color-temp",
        name="Ceiling",
        icon="mdi:lamp",
        tap_action=TOGGLE,
        hold_action=MORE_INFO,
    ),
    tile("cover.living_room", "cover-open-close", "cover-position"),
    tile("climate.living_room", "target-temperature", "climate-hvac-modes"),
    tile("media_player.tv", "media-player-playback", "media-player-volume-slider"),
    tile("number.target", "numeric-input"),
    tile("select.mode", "select-options"),
    tile("update.router"),
    tile("person.example", double_tap_action=NAVIGATE),
    tile("switch.pump", name=[{"type": "device"}, {"type": "entity"}]),
    tile("sensor.outdoor", state_content=["state", "last_changed"]),
    tile("binary_sensor.door", state_content="last_changed"),
    tile("script.good_night", hide_state=True, icon_tap_action=TOGGLE),
]
ONLY_IN_MUSHROOM = [
    tile("fan.bedroom", "fan-speed", "fan-oscillate"),
    tile("lock.front_door", "lock-commands"),
    tile(
        "vacuum.robot",
        {"type": "vacuum-commands", "commands": ["start_pause", "return_home"]},
    ),
    tile(
        "alarm_control_panel.house",
        {"type": "alarm-modes", "modes": ["armed_home", "disarmed"]},
    ),
    tile("sensor.outdoor", "trend-graph", name="Outside"),
]


@pytest.mark.parametrize(
    ("family", "cards"),
    [("mushroom", [*TILES, *ONLY_IN_MUSHROOM]), ("bubble", TILES)],
)
def test_there_and_back(family: str, cards: list[Config]) -> None:
    """Test that nothing gets lost on the way to another family and back."""
    source = board(*cards)
    there = convert(source, family)
    assert there.converted == len(cards)
    assert not (there.lost or there.unknown or there.decisions or there.kept)
    assert not there.missing_entities
    prefix = RULES.families[family].cards
    known = {rule.type for rule in prefix.values()}
    assert {card["type"] for card in cards_of(there)} <= known

    back = convert(there.config, "native")
    assert not (back.lost or back.unknown or back.decisions or back.kept)
    for card, expected in zip(cards_of(back), cards, strict=True):
        if "double_tap_action" in expected:
            # The address of the dashboard is a new one.
            path = {"navigation_path": "/new/kitchen"}
            expected = {**expected, "double_tap_action": {**NAVIGATE, **path}}
        assert card == expected


@pytest.mark.parametrize("family", ["mushroom", "bubble"])
def test_between_the_other_families(family: str) -> None:
    """Test the way without the native cards."""
    other = {"mushroom": "bubble", "bubble": "mushroom"}[family]
    first = convert(board(*TILES), family)
    second = convert(first.config, other)
    assert not (second.lost or second.unknown or second.missing_entities)
    types = {card["type"] for card in cards_of(second)}
    assert types <= {rule.type for rule in RULES.families[other].cards.values()}
    native = convert(second.config, "native")
    for card, expected in zip(cards_of(native), TILES, strict=True):
        facts = ("entity", "name", "tap_action", "hold_action", "icon_tap_action")
        assert {key: card.get(key) for key in facts} == {
            key: expected.get(key) for key in facts
        }
        assert {feature["type"] for feature in card.get("features", ())} == {
            feature["type"] for feature in expected.get("features", ())
        }


def test_own_cards_stay() -> None:
    """Test that a dashboard of the wanted family is only copied."""
    source = board(*TILES, *ONLY_IN_MUSHROOM)
    result = convert(source, "native")
    assert result.converted == 0
    assert cards_of(result)[:7] == TILES[:7]


def test_layout_and_visibility_stay() -> None:
    """Test the keys which every card has."""
    common = {
        "visibility": [
            {"condition": "state", "entity": "binary_sensor.door", "state": "on"}
        ],
        "grid_options": {"columns": 6, "rows": 2},
    }
    for family in ("mushroom", "bubble"):
        (card,) = convert_card(tile("switch.pump", **common), family)
        assert common.items() <= card.items()
        # Another view layout stays, too.
        source = {
            "views": [
                {
                    "type": "sidebar",
                    "cards": [tile("switch.pump", view_layout={"position": "sidebar"})],
                }
            ]
        }
        view = convert(source, family).config["views"][0]
        assert view["type"] == "sidebar"
        assert view["cards"][0]["view_layout"] == {"position": "sidebar"}


def test_old_actions() -> None:
    """Test that actions with their old names are taken over as they are."""
    action = {
        "action": "call-service",
        "service": "light.turn_on",
        "service_data": {"entity_id": "light.kitchen", "brightness_pct": 20},
    }
    (card,) = convert_card(tile("light.living_room", tap_action=action), "mushroom")
    assert card["tap_action"] == action


# Missing controls


def test_missing_control() -> None:
    """Test the decision for a control which the new card does not have."""
    source = board(
        tile("lock.front_door", "lock-commands", grid_options={"columns": 6}),
        tile("lock.front_door", "lock-commands", name="Again"),
    )
    result = convert(source, "bubble")
    # The original stays until the user chooses something else.
    assert cards_of(result) == cards_of(source)
    assert result.kept == {"tile": 2}
    (decision,) = result.decisions
    assert decision.key == "partly_feature_lock_commands"
    assert decision.placeholders == {"missing": "feature:lock-commands"}
    assert [option.key for option in decision.options] == [
        "without",
        "extra",
        "original",
    ]
    assert decision.default == "c"
    assert [place.title for place in decision.places] == ["lock.front_door", "Again"]

    result = convert(source, "bubble", {decision.key: "a"})
    first, second = cards_of(result)
    assert first["type"] == second["type"] == "custom:bubble-card"
    assert first["grid_options"] == {"columns": 6}
    assert list(result.lost) == ["feature:lock-commands"]
    assert result.converted == 2

    result = convert(source, "bubble", {decision.key: "b"})
    first, extra, *_ = cards_of(result)
    assert first["type"] == "custom:bubble-card"
    assert extra["type"] == "tile"
    assert extra["entity"] == "lock.front_door"
    assert extra["features"] == [{"type": "lock-commands"}]
    assert not result.lost


def test_unknown_keys_are_reported() -> None:
    """Test that nothing disappears silently."""
    card = tile("switch.pump", colour="red", card_mod={"style": "x"}, color="red")
    result = convert(board(card), "bubble")
    assert list(result.unknown) == ["colour"]
    # Known, but there is nothing similar
    assert set(result.changed) == {"card_mod", "color"}
    (place,) = result.unknown["colour"]
    assert (place.view, place.card, place.title) == ("Home", "tile", "switch.pump")


def test_button_card() -> None:
    """Test a card of another project which can only be read."""
    card = {
        "type": "custom:button-card",
        "entity": "light.kitchen",
        "name": "Lamp",
        "color": "auto",
        "show_state": True,
        "size": "20%",
        "tap_action": TOGGLE,
    }
    result = convert(board(card), "native")
    assert cards_of(result) == [tile("light.kitchen", name="Lamp", tap_action=TOGGLE)]
    assert list(result.changed) == ["size"]
    # States of its own are more than a look.
    card["state"] = [{"value": "on", "icon": "mdi:lamp"}]
    result = convert(board(card), "native")
    assert cards_of(result) == [card]
    (decision,) = result.decisions
    assert decision.key == "partly_state"
    assert not result.unknown


def test_unknown_cards_stay() -> None:
    """Test cards which nobody knows, or which have no counterpart."""
    cards = [
        {"type": "custom:example-card", "entity": "switch.pump"},
        {"type": "weather-forecast", "entity": "weather.home"},
        {"type": "history-graph", "entities": ["sensor.outdoor"]},
    ]
    result = convert(board(*cards), "mushroom")
    assert cards_of(result) == cards
    assert result.kept == {
        "custom:example-card": 1,
        "weather-forecast": 1,
        "history-graph": 1,
    }


# Templates


def test_own_templates_are_recognized() -> None:
    """Test a template card that shows the same as a native one."""
    source = board(tile("sensor.outdoor", state_content=["state", "last_changed"]))
    (card,) = cards_of(convert(source, "mushroom"))
    assert card["type"] == "custom:mushroom-template-card"
    # Without this, the card would have no icon.
    assert card["icon"] == "mdi:thermometer"
    assert "with_unit=True" in card["secondary"]


def test_templates_in_another_language() -> None:
    """Test that numbers look the same as before, and times stay translated."""

    def german(card: Config, family: str) -> Result:
        source = board(card, badges=[{"type": "entity", "entity": "sensor.outdoor"}])
        state = home(source)
        state.language = "de"
        return Converter(RULES, family, state, {}).run(source)

    result = german(tile("sensor.outdoor", "trend-graph"), "mushroom")
    (card,) = cards_of(result)
    number = "{{ states(entity, with_unit=True) | replace('.', ',') }}"
    assert card["secondary"] == number
    (badge,) = result.config["views"][0]["badges"]
    assert badge["content"] == number
    (back,) = cards_of(convert(result.config, "native"))
    assert back == tile("sensor.outdoor", "trend-graph")

    # Templates only know elapsed times in English.
    source = tile("sensor.outdoor", state_content=["state", "last_changed"])
    result = german(source, "mushroom")
    assert cards_of(result) == [source]
    (decision,) = result.decisions
    assert decision.key == "partly_content"
    badge = {
        "type": "entity",
        "entity": "sensor.outdoor",
        "state_content": "last_changed",
    }
    config = {"views": [{"badges": [badge]}]}
    state = home(config)
    state.language = "de"
    result = Converter(RULES, "mushroom", state, {}).run(config)
    assert result.config == config


def test_foreign_templates() -> None:
    """Test the decision for a card whose content is calculated."""
    card = {
        "type": "custom:mushroom-template-card",
        "entity": "sensor.outdoor",
        "primary": "Outside",
        "secondary": "{{ states('sensor.outdoor') | float * 2 }}",
        "tap_action": NAVIGATE,
    }
    result = convert(board(card), "native")
    (decision,) = result.decisions
    assert decision.kind == "template"
    assert [option.key for option in decision.options] == [
        "original",
        "nearest",
        "omit",
    ]
    (kept,) = cards_of(result)
    assert kept["secondary"] == card["secondary"]
    (nearest,) = convert_card(card, "native", {decision.key: "b"})
    assert nearest["type"] == "tile"
    assert nearest["entity"] == "sensor.outdoor"
    assert nearest["tap_action"]["navigation_path"] == "/new/kitchen"
    result = convert(board(card), "native", {decision.key: "c"})
    assert cards_of(result) == []
    assert result.missing_entities == ["sensor.outdoor"]


def test_template_without_entity() -> None:
    """Test a text which becomes a Markdown card."""
    card = {
        "type": "custom:mushroom-template-card",
        "primary": "{{ now().hour }}",
        "secondary": "Hello",
    }
    choices = {"template_custom_mushroom_template_card": "b"}
    (nearest,) = convert_card(card, "native", choices)
    assert nearest == {"type": "markdown", "content": "{{ now().hour }}\n\nHello"}


# Buttons, headings, and badges


@pytest.mark.parametrize("family", ["mushroom", "bubble"])
def test_button_without_entity(family: str) -> None:
    """Test a button which only opens another view."""
    button = {
        "type": "button",
        "name": "Kitchen",
        "icon": "mdi:fridge",
        "tap_action": NAVIGATE,
    }
    there = convert(board(button), family)
    (card,) = cards_of(there)
    assert "/new/kitchen" in str(card)
    (back,) = cards_of(convert(there.config, "native"))
    assert back == {
        "type": "shortcut",
        "label": "Kitchen",
        "icon": "mdi:fridge",
        "tap_action": {"action": "navigate", "navigation_path": "/new/kitchen"},
    }


HEADING = {
    "type": "heading",
    "heading": "Lights",
    "icon": "mdi:lamp",
    "tap_action": NAVIGATE,
    "badges": [
        {"type": "entity", "entity": "sensor.outdoor", "name": "Outside"},
        {"type": "button", "icon": "mdi:power", "tap_action": TOGGLE},
    ],
}


def test_heading_for_mushroom() -> None:
    """Test a heading whose badges need a card of their own."""
    result = convert(board(HEADING), "mushroom")
    title, chips = cards_of(result)
    assert title == {
        "type": "custom:mushroom-title-card",
        "title": "Lights",
        "title_tap_action": {"action": "navigate", "navigation_path": "/new/kitchen"},
    }
    assert chips == {
        "type": "custom:mushroom-chips-card",
        "chips": [
            {
                "type": "entity",
                "entity": "sensor.outdoor",
                "name": "Outside",
                # A chip would open a dialog, the badge before did not.
                "tap_action": {"action": "none"},
            },
            {"type": "template", "icon": "mdi:power", "tap_action": TOGGLE},
        ],
    }
    assert list(result.changed) == ["icon"]
    (decision,) = result.decisions
    assert decision.default == "b"
    # Both become one heading again.
    (back,) = cards_of(convert(result.config, "native"))
    assert back["heading"] == "Lights"
    assert back["badges"] == HEADING["badges"]

    result = convert(board(HEADING), "mushroom", {"heading_badges": "c"})
    assert cards_of(result)[0]["type"] == "heading"
    assert not result.changed
    result = convert(board(HEADING), "mushroom", {"heading_badges": "a"})
    assert len(cards_of(result)) == 1
    assert "badges" in result.lost


def test_heading_for_bubble() -> None:
    """Test a heading with small buttons, also for its own action."""
    result = convert(board(HEADING), "bubble")
    (card,) = cards_of(result)
    assert card["card_type"] == "separator"
    assert card["name"] == "Lights"
    assert card["sub_button"]["main"] == [
        {
            "entity": "sensor.outdoor",
            "name": "Outside",
            "state_content": ["state"],
            "state_background": False,
            "tap_action": {"action": "none"},
        },
        {"icon": "mdi:power", "state_background": False, "tap_action": TOGGLE},
        {
            "icon": "mdi:chevron-right",
            "state_background": False,
            "tap_action": {"action": "navigate", "navigation_path": "/new/kitchen"},
        },
    ]
    assert not result.lost


def test_badges() -> None:
    """Test the badges of a view."""
    badges = [
        "person.example",
        {"type": "entity", "entity": "sensor.outdoor", "color": "blue"},
        {"type": "entity", "entity": "switch.pump", "show_state": False},
    ]
    source = board(tile("switch.pump"), badges=badges)
    mushroom = convert(source, "mushroom")
    new = mushroom.config["views"][0]["badges"]
    assert {badge["type"] for badge in new} == {"custom:mushroom-template-badge"}
    assert [badge["entity"] for badge in new] == [
        "person.example",
        "sensor.outdoor",
        "switch.pump",
    ]
    assert new[0]["label"] == "{{ state_attr(entity, 'friendly_name') }}"
    assert new[1]["color"] == "blue"
    assert "content" not in new[2]
    back = convert(mushroom.config, "native").config["views"][0]["badges"]
    assert back == [
        {"type": "entity", "entity": "person.example", "show_name": True},
        {"type": "entity", "entity": "sensor.outdoor", "color": "blue"},
        {"type": "entity", "entity": "switch.pump", "show_state": False},
    ]

    bubble = convert(source, "bubble")
    (decision,) = bubble.decisions
    assert decision.kind == "badges"
    view = bubble.config["views"][0]
    assert "badges" not in view
    (bar,) = view["sections"][0]["cards"]
    assert bar["card_type"] == "sub-buttons"
    (group,) = bar["sub_button"]["bottom"]
    assert len(group["group"]) == 3
    view = convert(source, "bubble", {"badges": "b"}).config["views"][0]
    assert view["badges"][1:] == badges[1:]
    assert len(view["sections"]) == 1


# Lists


@pytest.mark.parametrize(("kind", "default"), [("entities", "a"), ("glance", "b")])
def test_lists(kind: str, default: str) -> None:
    """Test the decision for a card with several entities."""
    card = {
        "type": kind,
        "title": "Things",
        "entities": [
            "switch.pump",
            {"entity": "sensor.outdoor", "name": "Outside", "tap_action": TOGGLE},
        ],
    }
    result = convert(board(card), "mushroom")
    (decision,) = result.decisions
    assert decision.default == default
    title, box = convert_card(card, "mushroom", {decision.key: "b"})
    assert title["title"] == "Things"
    assert [item["entity"] for item in box["cards"]] == [
        "switch.pump",
        "sensor.outdoor",
    ]
    assert box["cards"][1]["name"] == "Outside"
    assert box["cards"][1]["tap_action"] == TOGGLE
    # Rows with something else than an entity cannot be converted.
    card["entities"].append({"type": "weblink", "url": "https://example.com"})
    result = convert(board(card), "mushroom")
    assert not result.decisions
    assert cards_of(result) == [card]


# Cards around others


def test_containers() -> None:
    """Test cards inside of others, also inside of cards from other projects."""
    pump = tile("switch.pump")
    condition = [{"entity": "binary_sensor.door", "state": "on"}]
    cards = [
        {"type": "horizontal-stack", "cards": [pump, HEADING]},
        {"type": "conditional", "conditions": condition, "card": pump},
        {
            "type": "custom:tabbed-card",
            "tabs": [{"attributes": {"label": "A"}, "card": pump}],
        },
    ]
    stack, conditional, tabbed = cards_of(convert(board(*cards), "mushroom"))
    assert [card["type"] for card in stack["cards"]] == [
        "custom:mushroom-entity-card",
        "custom:mushroom-title-card",
        "custom:mushroom-chips-card",
    ]
    assert conditional["conditions"] == condition
    assert conditional["card"]["type"] == "custom:mushroom-entity-card"
    assert tabbed["tabs"][0]["attributes"] == {"label": "A"}
    assert tabbed["tabs"][0]["card"]["type"] == "custom:mushroom-entity-card"


def test_one_card_becomes_several_ones() -> None:
    """Test a place which only has room for one card."""
    card = {
        "type": "conditional",
        "conditions": [{"entity": "binary_sensor.door", "state": "on"}],
        "card": HEADING,
    }
    (result,) = convert_card(card, "mushroom")
    assert result["card"]["type"] == "vertical-stack"
    assert len(result["card"]["cards"]) == 2


def test_filters() -> None:
    """Test that a filter stays, but creates the new cards."""
    options = {"type": "tile", "color": "green", "tap_action": TOGGLE}
    card = auto_entities({"domain": "switch", "options": options})
    (result,) = convert_card(card, "mushroom")
    assert result["type"] == "custom:auto-entities"
    (include,) = result["filter"]["include"]
    assert include["domain"] == "switch"
    assert include["options"] == {
        "type": "custom:mushroom-entity-card",
        "icon_color": "green",
        "tap_action": TOGGLE,
    }
    # A control for which the entity has to be known
    options = tile("x", "light-color-temp")
    del options["entity"]
    card = auto_entities({"domain": "light", "options": options})
    result = convert(board(card), "bubble")
    assert cards_of(result) == [card]
    assert result.kept == {"custom:auto-entities": 1}


# Rooms

AREA = {
    "type": "area",
    "area": "kitchen",
    "tap_action": NAVIGATE,
    "sensor_classes": ["temperature", "humidity"],
    "features": [{"type": "area-controls"}],
    "exclude_entities": ["switch.kettle"],
}
KITCHEN = {
    "title": "Kitchen",
    "path": "kitchen",
    "type": "sections",
    "sections": [{"type": "grid", "cards": [tile("light.kitchen")]}],
}


def test_room_for_mushroom() -> None:
    """Test the area card, which only has a similar one."""
    source = board(AREA)
    result = convert(source, "mushroom")
    (decision,) = result.decisions
    assert [option.key for option in decision.options] == [
        "card",
        "original",
        "subview",
    ]
    (card,) = cards_of(result)
    assert card["type"] == "custom:mushroom-template-card"
    assert card["area"] == "kitchen"
    assert card["primary"] == "Kitchen"
    assert card["features"] == [{"type": "area-controls"}]
    assert "states('sensor.kitchen_temperature', with_unit=True)" in card["secondary"]
    # Everything that has no counterpart is in the report.
    assert set(result.changed) == {"exclude_entities"}
    # And back
    (back,) = cards_of(convert(result.config, "native"))
    assert back["type"] == "area"
    assert back["area"] == "kitchen"
    assert back["features"] == [{"type": "area-controls"}]
    assert back["sensor_classes"] == ["temperature", "humidity"]

    result = convert(source, "mushroom", {"area": "c"})
    assert len(result.config["views"]) == 2
    room = result.config["views"][1]
    assert room["subview"] is True
    assert cards_of(result)[0]["tap_action"]["navigation_path"] == "/new/room-kitchen"
    found = entity_ids(room)
    assert {"light.kitchen", "switch.kettle", "sensor.kitchen_humidity"} <= found
    assert "sensor.kitchen_signal" not in found


def test_what_a_room_loses() -> None:
    """Test that only things are mentioned which were there before."""

    def losses(picture: str | None = None, **more: Any) -> list[str]:
        source = board({"type": "area", "area": "kitchen", **more})
        areas = {"kitchen": replace(AREAS["kitchen"], picture=picture)}
        state = snapshot(HOME, source, areas=areas)
        result = Converter(RULES, "mushroom", state, {}).run(source)
        return result.decisions[0].options[0].lost

    assert losses() == []
    assert losses("/api/image/1") == ["picture"]
    assert losses("/api/image/1", display_type="compact") == []
    assert losses(display_type="camera") == ["picture"]
    assert losses(alert_classes=["smoke"]) == ["alerts"]
    assert losses(sensor_classes=["temperature", "humidity"]) == []
    # The average of all sensors, there are none of this kind
    assert losses(sensor_classes=["temperature", "power"]) == ["values"]


def test_room_with_templates() -> None:
    """Test a card for a room with a text that only a template can show."""
    card = {
        "type": "custom:mushroom-template-card",
        "area": "kitchen",
        "primary": "Kitchen",
        "secondary": "{{ states('light.kitchen') }}",
    }
    result = convert(board(card), "native")
    (decision,) = result.decisions
    assert decision.kind == "template"
    assert decision.options[1].cards == [
        {"type": "area", "area": "kitchen", "name": "Kitchen"}
    ]
    result = convert(board(card), "bubble")
    assert result.decisions[0].options[0].lost == ["template"]


def test_room_for_bubble() -> None:
    """Test the pop-up with the content of a room."""
    source = board(AREA)
    source["views"].append(deepcopy(KITCHEN))
    result = convert(source, "bubble")
    (decision,) = result.decisions
    assert [option.key for option in decision.options] == ["card", "popup"]
    assert decision.default == "b"
    button, popup = cards_of(result)
    assert button["button_action"]["tap_action"]["navigation_path"] == "#kitchen"
    assert popup["card_type"] == "pop-up"
    assert popup["hash"] == "#kitchen"
    # The content comes from the view to which the room led before.
    assert [card["entity"] for card in popup["cards"]] == ["light.kitchen"]
    assert popup["cards"][0]["type"] == "custom:bubble-card"

    # Pop-ups become a view of their own again.
    back = convert(result.config, "native")
    views = back.config["views"]
    assert [view["title"] for view in views] == ["Home", "Kitchen", "Kitchen"]
    (card,) = cards_of(back)
    assert card["tap_action"]["navigation_path"] == "/new/kitchen"
    assert cards_of(back, 2)[0]["entity"] == "light.kitchen"


# The complete dashboard


@pytest.mark.parametrize("family", ["mushroom", "bubble"])
def test_everything_is_in_the_result_or_in_the_report(family: str) -> None:
    """Test that all views and all entities of the source are taken over."""
    source = board(
        AREA,
        HEADING,
        *TILES,
        *ONLY_IN_MUSHROOM,
        {"type": "entities", "entities": ["switch.pump", "sensor.outdoor"]},
        badges=["person.example"],
    )
    source["views"].append(deepcopy(KITCHEN))
    result = convert(source, family)
    assert [view["title"] for view in result.config["views"]] == ["Home", "Kitchen"]
    lost = entity_ids(source) - entity_ids(result.config)
    # Only mentioned to be left out, so nobody misses it. It is in the report anyway.
    assert sorted(lost) == result.missing_entities == ["switch.kettle"]
    kept = [node.type for node in walk(result.config) if node.type == "tile"]
    assert len(kept) == result.kept.get("tile", 0)
