"""Test the cards which replace a filter with a short list."""

from collections.abc import Iterable
from typing import Any

import pytest

from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.filters import evaluate
from custom_components.dashboard_tools.findings import apply
from custom_components.dashboard_tools.lists import native_list
from custom_components.dashboard_tools.neutral import as_list
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Entity, Snapshot
from custom_components.dashboard_tools.walk import Node

from .builders import RULES, TILES, auto_entities, entity, sensor, snapshot

STATES = ("on", "off", "unavailable", "unknown", "0", "5", "5.5", "20", "-3")
DOORS = [entity(f"binary_sensor.door_{number}") for number in (1, 2, 10)]
WINDOWS = [entity(f"binary_sensor.window_{number}") for number in (1, 2)]
SWITCHES = [entity(f"switch.pump_{number}", area="garden") for number in (1, 2)]
POWER = [sensor(f"sensor.plug_{n}_power", "7", "power", "W") for n in range(1, 4)]
HOME = [*DOORS, *WINDOWS, *SWITCHES, *POWER]
TILE = {"options": {"type": "tile"}}
IN_A_SECTION = ("views", 0, "sections", 0, "cards", 0)


def home_with(entities: Iterable[Entity]) -> Snapshot:
    """Return a home with these entities."""
    return snapshot(entities, {})


def convert(
    config: Config, path: tuple[Any, ...] = ("views", 0, "cards", 0)
) -> tuple[str, list[Config]] | None:
    """Return the suggestion for a filter card."""
    home = home_with(HOME)
    return native_list(Node(path, config, 0, "Home"), evaluate(config, home), home)


def cards_of(config: Config, **more: Any) -> list[Config]:
    """Return the new cards."""
    found = convert(config, **more)
    assert found is not None
    return found[1]


def test_list() -> None:
    """Test that a list keeps its card, its options, and its order."""
    card = auto_entities(
        {"entity_id": "switch.pump_*", "options": {"name": "Pump"}},
        {"entity_id": "binary_sensor.door_*"},
        card={"type": "glance", "title": "Garden", "columns": 3},
        entities=["sensor.plug_1_power", {"entity": "switch.pump_2", "icon": "mdi:x"}],
    )
    assert convert(card) == (
        "list",
        [
            {
                "type": "glance",
                "title": "Garden",
                "columns": 3,
                "entities": [
                    "sensor.plug_1_power",
                    {"entity": "switch.pump_2", "icon": "mdi:x"},
                    {"entity": "switch.pump_1", "name": "Pump"},
                    "binary_sensor.door_1",
                    "binary_sensor.door_2",
                    "binary_sensor.door_10",
                ],
            }
        ],
    )


def test_order() -> None:
    """Test the orders which do not depend on the states."""
    rules = [{"domain": "switch"}, {"entity_id": "binary_sensor.door_*"}]
    doors = [f"binary_sensor.door_{number}" for number in (1, 2, 10)]
    pumps = ["switch.pump_1", "switch.pump_2"]
    for sort, expected in (
        (None, pumps + doors),
        ({"method": "friendly_name"}, doors + pumps),
        ({"method": "friendly_name", "reverse": True}, (doors + pumps)[::-1]),
        ({"method": "entity_id"}, doors + pumps),
        # Nobody knows the order at a later time.
        ({"method": "state", "reverse": True}, doors + pumps),
    ):
        card = auto_entities(*rules, **({"sort": sort} if sort else {}))
        assert cards_of(card)[0]["entities"] == expected, sort


def test_distribution() -> None:
    """Test a limit for a power."""
    rule = {"entity_id": "sensor.plug_*", "state": ">= 5"}
    names = [f"sensor.plug_{number}_power" for number in range(1, 4)]
    card = auto_entities(rule, card={"type": "glance", "title": "Active"})
    assert convert(card) == (
        "distribution",
        [{"type": "distribution", "title": "Active", "entities": names}],
    )
    # The name stays.
    named = auto_entities({**rule, "options": {"name": "Plug"}})
    assert cards_of(named)[0]["entities"][0] == {"entity": names[0], "name": "Plug"}
    # This card cannot do everything.
    options = {"tap_action": {"action": "none"}}
    card = auto_entities({**rule, "state": "> 5", "options": options})
    assert convert(card) == (
        "threshold",
        [
            {
                "type": "entity-filter",
                "entities": [{"entity": name, **options} for name in names],
                "conditions": [{"condition": "numeric_state", "above": 5}],
                "card": {"type": "entities"},
            }
        ],
    )


def test_entity_filter() -> None:
    """Test conditions for the state."""
    card = auto_entities(
        {"domain": "binary_sensor"},
        card={"type": "entities", "title": "Doors"},
        exclude=[{"state": "off"}, {"state": "unavailable"}, {"state": "off"}],
        show_empty=False,
    )
    ((kind, (new,)),) = [convert(card)]
    assert kind == "threshold"
    assert new["conditions"] == [
        {"condition": "state", "state_not": ["off", "unavailable"]}
    ]
    assert new["show_empty"] is False
    assert new["card"] == {"type": "entities", "title": "Doors"}

    card = auto_entities(
        {"entity_id": "*door*", "state": "on"},
        {"domain": "switch", "state": "off", "options": {"name": "Pump"}},
        {"entity_id": "sensor.plug_1_power"},
    )
    (new,) = cards_of(card)
    assert "conditions" not in new
    assert new["entities"][0] == {
        "entity": "binary_sensor.door_1",
        "conditions": [{"condition": "state", "state": "on"}],
    }
    assert new["entities"][3] == {
        "entity": "switch.pump_1",
        "name": "Pump",
        "conditions": [{"condition": "state", "state": "off"}],
    }
    assert new["entities"][-1] == "sensor.plug_1_power"


def test_cards() -> None:
    """Test tiles with different options."""
    card = auto_entities(
        {
            "entity_id": "*door*",
            "state": "on",
            "options": {"type": "tile", "icon": "mdi:door-open"},
        },
        {
            "entity_id": "*window*",
            "state": "on",
            "options": {
                "type": "tile",
                "tap_action": {
                    "action": "perform-action",
                    "perform_action": "script.close",
                    "data": {"window": "this.entity_id"},
                },
                "visibility": [{"condition": "screen", "media_query": "print"}],
            },
        },
        exclude=[{"state": "unavailable"}],
        show_empty=False,
        **TILES,
    )
    found = convert(card)
    assert found is not None
    assert found[0] == "visibility"
    (grid,) = found[1]
    assert {key: value for key, value in grid.items() if key != "cards"} == {
        "type": "grid",
        "columns": 2,
        "square": False,
    }
    assert grid["cards"][0] == {
        "type": "tile",
        "entity": "binary_sensor.door_1",
        "icon": "mdi:door-open",
        "visibility": [
            {"condition": "state", "entity": "binary_sensor.door_1", "state": "on"}
        ],
    }
    window = grid["cards"][3]
    assert window["tap_action"]["data"] == {"window": "binary_sensor.window_1"}
    assert [item["condition"] for item in window["visibility"]] == ["screen", "state"]


@pytest.mark.parametrize(
    ("inner", "path", "domain", "expected"),
    [
        # A section is a grid itself.
        ({"columns": 2, "square": False}, IN_A_SECTION, "switch", [{}, {}]),
        (
            {"columns": 1, "square": False},
            IN_A_SECTION,
            "switch",
            [{"grid_options": {"columns": 12}}] * 2,
        ),
        # These look different.
        ({"columns": 2}, IN_A_SECTION, "switch", None),
        ({"square": False}, IN_A_SECTION, "switch", None),
        ({"columns": 2, "square": False, "title": "x"}, IN_A_SECTION, "switch", None),
        (
            {"columns": 2, "square": False},
            (*IN_A_SECTION, "cards", 1),
            "switch",
            None,
        ),
        ({"type": "vertical-stack"}, IN_A_SECTION, "switch", None),
        ({"type": "custom:layout-card"}, IN_A_SECTION, "switch", None),
        ({"type": "custom:layout-card"}, IN_A_SECTION, "media_player", None),
        # One card needs no stack.
        ({"type": "vertical-stack"}, IN_A_SECTION, "media_player", [{}]),
        ({"columns": 1}, IN_A_SECTION, "media_player", [{}]),
        ({"columns": 3}, IN_A_SECTION, "media_player", None),
    ],
)
def test_arrangement(
    inner: Config, path: tuple[Any, ...], domain: str, expected: list[Config] | None
) -> None:
    """Test that the cards stay in their grid if there is a reason for it."""
    config = auto_entities(
        {"domain": domain, **TILE},
        card={"type": "grid", **inner},
        card_param="cards",
    )
    home = home_with([*HOME, entity("media_player.radio")])
    node = Node(path, config, 0, "Home")
    found = native_list(node, evaluate(config, home), home)
    assert found is not None
    kind, cards = found
    assert kind == "tiles"
    if expected is None:
        assert [{key: value for key, value in cards[0].items() if key != "cards"}] == [
            config["card"]
        ]
        cards = cards[0]["cards"]
    else:
        assert [
            {key: value for key, value in card.items() if key not in ("type", "entity")}
            for card in cards
        ] == expected
    assert {card["type"] for card in cards} == {"tile"}
    assert len(cards) == (2 if domain == "switch" else 1)


@pytest.mark.parametrize(
    "config",
    [
        # Only some of the entities
        auto_entities({"domain": "switch"}, sort={"method": "state", "count": 1}),
        auto_entities({"domain": "switch", "sort": {"method": "state", "first": 1}}),
        # Lines between the groups
        auto_entities({"domain": "switch"}, sort=[{"method": "area", "divider": True}]),
        auto_entities({"domain": "switch"}, sort={"method": "area", "divider": True}),
        auto_entities({"type": "section", "label": "x"}, {"domain": "switch"}),
        auto_entities({"domain": "switch"}, entities=[{"type": "divider"}]),
        # Who changes the area changes the list.
        auto_entities({"domain": "switch", "area": "garden"}),
        # Only the filter card can do these.
        auto_entities({"domain": "switch", "rename": {"find": "x"}}),
        auto_entities({"domain": "switch", "options": {"eval_js": True}}),
        auto_entities({"domain": "switch"}, fire_dom_event={"example": {}}),
        auto_entities({"domain": "switch"}, card_mod={"style": "x"}),
        auto_entities({"domain": "switch", "state": "on"}, **{"else": {"type": "x"}}),
        # Native conditions are different.
        auto_entities({"domain": "switch", "state": "/on|off/"}),
        auto_entities({"domain": "switch", "state": "o*"}),
        auto_entities({"domain": "switch", "state": "!= 5"}),
        auto_entities({"domain": "switch", "state": ">= 5"}),
        auto_entities({"domain": "switch", "state": 5}),
        auto_entities({"domain": "switch", "last_changed": "< 5"}),
        auto_entities({"domain": "switch", "state": "on", "last_changed": "< 5"}),
        auto_entities({"domain": "switch", "not": {"state": "on"}}),
        auto_entities({"domain": "switch"}, exclude=[{"state": "> 5"}]),
        auto_entities(
            {"domain": "switch", "state": "> 5"}, {"domain": "switch", "state": "on"}
        ),
        auto_entities(
            {"domain": "switch", "state": "> 5"}, {"domain": "switch", "state": "< 1"}
        ),
        # Always empty
        auto_entities({"domain": "switch", "state": "on"}, exclude=[{"state": "on"}]),
        # Another color for each state
        auto_entities(
            {"domain": "switch", "state": "on", "options": {"color": "red"}},
            {"domain": "switch", "state": "off", "options": {"color": "blue"}},
        ),
        # Nobody knows what these cards do with the entities.
        auto_entities({"domain": "switch"}, card_param="chips"),
        auto_entities({"domain": "switch"}, card={"type": "glance", "entities": []}),
        auto_entities({"domain": "switch"}, card_param="cards"),
        # The title would stay.
        auto_entities(
            {"domain": "switch", "state": "on", **TILE},
            card={"type": "grid", "title": "x"},
            card_param="cards",
            show_empty=False,
        ),
    ],
)
def test_no_suggestion(config: Config) -> None:
    """Test filters for which there is no equal card."""
    assert convert(config) is None


def test_broken_card() -> None:
    """Test a card which does not work at all."""
    assert convert({**auto_entities({"domain": "switch"}), "card": "glance"}) is None


def is_visible(shown: list[Config], state: str) -> bool:
    """Evaluate conditions in the same way as the frontend."""

    def number(value: str) -> float:
        try:
            return float(value)
        except ValueError:
            return float("nan")

    def is_met(item: Config) -> bool:
        if item["condition"] == "numeric_state":
            return (
                number(state) > item["above"]
                if "above" in item
                else number(state) < item["below"]
            )
        if "state" in item:
            return state in as_list(item["state"])
        return state not in as_list(item["state_not"])

    return all(is_met(item) for item in shown)


@pytest.mark.parametrize(
    ("include", "exclude"),
    [
        ([{"state": "on"}], None),
        ([{"state": "on"}], [{"state": "unavailable"}]),
        ([{"state": "on"}, {"state": "off"}], [{"state": "off"}]),
        ([{"state": "> 5"}], None),
        ([{"state": "< 5"}], [{"state": "0"}, {"state": "unavailable"}]),
        ([{"state": "> -3.5"}], [{"state": "-3"}, {"state": "unknown"}]),
        ([{}], [{"state": "0"}, {"state": "unavailable"}, {"state": "unknown"}]),
        ([{}, {"state": "on"}], [{"state": "off"}]),
    ],
)
def test_same_entities(include: list[Config], exclude: list[Config] | None) -> None:
    """Test that the new card shows the same entities in every state."""
    for more in ({}, TILES):
        config = auto_entities(
            *(
                {"domain": "sensor", **rule, **(TILE if more else {})}
                for rule in include
            ),
            exclude=exclude,
            **more,
        )
        home = home_with(
            entity(f"sensor.value_{number}", state)
            for number, state in enumerate(STATES)
        )
        selection = evaluate(config, home)
        found = native_list(Node(("cards", 0), config, 0, "Home"), selection, home)
        assert found is not None
        (new,) = found[1]
        rows = [
            row if isinstance(row, dict) else {"entity": row}
            for row in (new["cards"] if more else new["entities"])
        ]
        visible = [
            row["entity"]
            for row in rows
            if is_visible(
                row.get("visibility")
                or row.get("conditions")
                or new.get("conditions", []),
                home.entities[row["entity"]].state,
            )
        ]
        assert sorted(visible) == sorted(selection.current)


def test_visibility_of_the_filter_stays() -> None:
    """Test that conditions of the old card also hide the new ones."""
    phone = {"condition": "screen", "media_query": "(max-width: 767px)"}
    card = auto_entities(
        {"domain": "switch", "state": "on", **TILE},
        card={"type": "grid", "columns": 2, "square": False},
        card_param="cards",
        visibility=[phone],
    )
    dashboard = {
        "views": [{"path": "home", "type": "sections", "sections": [{"cards": [card]}]}]
    }
    findings = Checker(dashboard, snapshot(HOME, dashboard), RULES).run()
    (finding,) = [item for item in findings if item.key == "filter_fixed_visibility"]
    new = apply(dashboard, finding.edits)["views"][0]["sections"][0]["cards"]
    assert len(new) == 2
    for item in new:
        assert item["visibility"][0] == phone
        assert item["visibility"][1]["entity"] == item["entity"]
