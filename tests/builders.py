"""Build artificial homes and dashboards. All names are examples."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from custom_components.dashboard_tools.checks import TemplateUse
from custom_components.dashboard_tools.rules import Config, Rules, load_rules
from custom_components.dashboard_tools.snapshot import (
    Area,
    Device,
    Entity,
    Resource,
    Snapshot,
)
from custom_components.dashboard_tools.walk import walk

RULES: Rules = load_rules()
MUSHROOM = RULES.families["mushroom"]
NOW = datetime(2026, 5, 10, 12, tzinfo=UTC)

FILTER = "custom:auto-entities"
FLOORPLAN = "custom:floorplan-card"
# Options for a filter card with tiles
TILES: dict[str, Any] = {
    "card": {"type": "grid", "columns": 2, "square": False},
    "card_param": "cards",
}
MATTER_TEMPLATE = (
    "{% set ns = namespace(found=[]) %}{% for item in integration_entities('matter') %}"
    "{% if is_state(item, 'unavailable') and now() - states[item].last_changed > "
    "timedelta(minutes=10) %}{% set ns.found = ns.found + [item] %}{% endif %}"
    "{% endfor %}{{ ns.found }}"
)


def entity(
    entity_id: str,
    state: str = "on",
    name: str | None = None,
    *,
    changed: datetime | None = None,
    attributes: dict[str, Any] | None = None,
    **details: Any,
) -> Entity:
    """Return an entity."""
    text = name or entity_id.partition(".")[2].replace("_", " ").title()
    return Entity(
        entity_id,
        text,
        state,
        {"friendly_name": text, **(attributes or {})},
        changed or NOW - timedelta(days=1),
        **details,
    )


def sensor(
    entity_id: str, state: str, device_class: str, unit: str, **more: Any
) -> Entity:
    """Return a sensor with a device class."""
    return entity(
        entity_id,
        state,
        attributes={
            "device_class": device_class,
            "unit_of_measurement": unit,
            "state_class": "measurement",
        },
        **more,
    )


def snapshot(entities: Iterable[Entity], dashboard: Config, **details: Any) -> Snapshot:
    """Return the state of an artificial home."""
    result = Snapshot(
        entities={item.entity_id: item for item in entities},
        home_assistant=RULES.families["native"].checked_version,
        now=NOW,
        **details,
    )
    for node in walk(dashboard):
        if node.type.startswith("custom:"):
            result.used_types[node.type] = result.used_types.get(node.type, 0) + 1
    return result


def auto_entities(
    *include: Config, card: Config | None = None, exclude: Any = None, **more: Any
) -> Config:
    """Return a filter card."""
    content: Config = {"include": list(include)}
    if exclude:
        content["exclude"] = exclude
    return {
        "type": FILTER,
        "card": card or {"type": "entities"},
        "filter": content,
        **more,
    }


def _floorplan(name: str, *, swapped: bool) -> Config:
    """Return a floor plan. In one of them, two lamps are mixed up."""
    lamps = ["light.hall_left", "light.hall_right"]
    if swapped:
        lamps.reverse()
    rules: list[Config] = [
        {
            "entity": lamp,
            "element": f"lamp_{number}",
            "tap_action": {
                "action": "call-service",
                "service": "light.toggle",
                "service_data": {"entity_id": lamp},
            },
        }
        for number, lamp in enumerate(lamps)
    ]
    rules.extend(
        {
            "entity": f"binary_sensor.window_{number}",
            "element": f"window_{number}",
            "state_action": {
                "action": "call-service",
                "service": "floorplan.class_set",
                "service_data": {
                    "class": '${entity.state === "on" ? "open" : "closed"}'
                },
            },
        }
        for number in range(1, 5)
    )
    rules.append({"entity": "media_player.terrace_terrace", "element": "speaker"})
    return {
        "type": FLOORPLAN,
        "config": {"image": f"/local/floorplan/{name}.svg", "rules": rules},
    }


def problem_dashboard() -> Config:
    """Return a dashboard with many typical problems."""
    plug = {"options": {"type": "tile"}}
    return {
        "views": [
            {
                # The first view has no address.
                "title": "Home",
                "badges": [
                    {
                        "type": "entity",
                        "entity": "sensor.outdoor_temperature",
                        "name": "Outside",
                        "show_name": True,
                        "show_state": True,
                        "show_icon": True,
                    }
                ],
                "cards": [
                    {"type": "area", "area": "kitchen", "navigation_path": "kitchen"},
                    {
                        "type": "tile",
                        "entity": "light.living_room",
                        "name": "Ceiling",
                        "vertical": False,
                        "hide_state": False,
                        "features_position": "bottom",
                    },
                    {
                        "type": "tile",
                        "entity": "sensor.outdoor_temperature",
                        "state_content": ["state", "last_changed"],
                    },
                    *(
                        {"type": "tile", "entity": f"switch.wall_{n}", "color": "red"}
                        for n in range(1, 3)
                    ),
                ],
            },
            {
                "title": "Floor plan",
                "path": "floorplan",
                "cards": [
                    _floorplan("landscape", swapped=False),
                    _floorplan("portrait", swapped=True),
                ],
            },
            {
                "title": "Solar",
                "path": "solar",
                "cards": [
                    auto_entities(
                        {"entity_id": "sensor.*_sum_used"},
                        card={"type": "entities", "title": "Used"},
                    ),
                    auto_entities(
                        {"entity_id": "sensor.plug_*_power", "state": "> 3"},
                        card={"type": "glance", "title": "Active plugs"},
                        sort={"method": "state", "numeric": True, "reverse": True},
                    ),
                    auto_entities(
                        {"entity_id": "sensor.plug_*_energy", "state": "> 0.5"},
                        card={"type": "entities", "title": "Energy"},
                    ),
                    {
                        "type": "history-graph",
                        "entities": ["sensor.plug_1_power"],
                        "hours_to_show": 168,
                    },
                ],
            },
            {
                "title": "Network",
                "path": "network",
                "cards": [
                    auto_entities(
                        {"entity_id": "switch.internet_*"},
                        exclude=[{"state": "Nicht verfügbar"}],
                    ),
                    {
                        "type": "custom:router-devices-card",
                        "title": "Router",
                        **{f"color_{number}": "" for number in range(10)},
                    },
                ],
            },
            {
                "title": "Server",
                "path": "server",
                "cards": [
                    auto_entities(
                        {
                            "entity_id": "switch.container_*",
                            "state": "on",
                            "options": {"type": "tile", "color": "green"},
                        },
                        title="Active",
                        **TILES,
                    ),
                    auto_entities(
                        {
                            "entity_id": "switch.container_*",
                            "state": "off",
                            "options": {"type": "tile", "color": "red"},
                        },
                        title="Active",
                        **TILES,
                    ),
                ],
            },
            {
                "title": "Devices",
                "path": "devices",
                "cards": [
                    auto_entities({"device": "Aquarium"}),
                    auto_entities({"device": "Printer"}),
                    auto_entities({"device": "Weather station"}),
                    {
                        "type": FILTER,
                        "card": {"type": "entities", "title": "Offline"},
                        "filter": {"template": MATTER_TEMPLATE},
                    },
                    auto_entities(
                        {"attributes": {"device_class": "battery"}, "state": "< 20"}
                    ),
                ],
            },
            {
                "title": "Garden",
                "path": "garden",
                "cards": [
                    auto_entities(
                        {"entity_id": "sensor.pollen_*", "state": "> 0"},
                        card={"type": "glance", "title": "Pollen"},
                        sort={"method": "state", "reverse": True},
                    ),
                    auto_entities(
                        {"entity_id": "binary_sensor.window_*", "state": "on", **plug},
                        **TILES,
                    ),
                    auto_entities(
                        {"entity_id": "switch.socket_*", **plug},
                        exclude=[
                            {"entity_id": f"switch.old_socket_{number}"}
                            for number in range(1, 7)
                        ],
                        **TILES,
                    ),
                ],
            },
            {
                "title": "Music",
                "path": "music",
                "cards": [
                    {"type": "media-control", "entity": "media_player.terrace_2"}
                ],
            },
        ]
    }


def problem_home() -> Snapshot:
    """Return the home for the dashboard with problems."""
    devices = {
        "aquarium": Device("aquarium", "Aquarium"),
        "printer": Device("printer", "Printer"),
        "weather": Device("weather", "Weather station"),
        "speaker_1": Device("speaker_1", "Terrace"),
        "speaker_2": Device("speaker_2", "Terrace"),
    }
    entities = [
        sensor("sensor.outdoor_temperature", "12.3", "temperature", "°C"),
        entity("light.living_room"),
        entity("light.hall_left"),
        entity("light.hall_right"),
        *(entity(f"switch.wall_{number}") for number in range(1, 3)),
        *(
            entity(
                f"binary_sensor.window_{number}",
                "unavailable" if number == 4 else "off",
                attributes={"device_class": "window"},
            )
            for number in range(1, 5)
        ),
        *(
            sensor(f"sensor.plug_{number}_power", str(number), "power", "W")
            for number in range(1, 11)
        ),
        *(
            sensor(f"sensor.plug_{number}_energy", str(number / 4), "energy", "kWh")
            for number in range(1, 11)
        ),
        *(entity(f"switch.internet_{number}") for number in range(20)),
        *(
            entity(f"switch.container_{number}", "on" if number % 3 else "off")
            for number in range(10)
        ),
        *(
            entity(f"sensor.aquarium_{number}", "unavailable", device="aquarium")
            for number in range(15)
        ),
        *(
            entity(f"sensor.printer_{number}", "unavailable", device="printer")
            for number in range(10)
        ),
        *(entity(f"sensor.weather_{n}", "5", device="weather") for n in range(30)),
        *(entity(f"sensor.matter_{n}", "1", integration="matter") for n in range(300)),
        *(
            sensor(f"sensor.remote_{number}_battery", "80", "battery", "%")
            for number in range(20)
        ),
        *(entity(f"sensor.pollen_{number}", str(number % 3)) for number in range(6)),
        *(entity(f"switch.socket_{number}") for number in range(6)),
        entity("media_player.terrace_2", "idle", "Terrace", device="speaker_1"),
        entity(
            "media_player.terrace_terrace",
            "idle",
            "Terrace Terrace",
            device="speaker_2",
        ),
    ]
    result = snapshot(
        entities,
        problem_dashboard(),
        devices=devices,
        areas={"kitchen": Area("kitchen", "Kitchen")},
        resources=[
            Resource(
                "/hacsfiles/lovelace-auto-entities/auto-entities.js",
                90_000,
                frozenset({"auto-entities"}),
            ),
            Resource(
                "/hacsfiles/ha-floorplan/floorplan.js",
                900_000,
                frozenset({"floorplan-card"}),
            ),
            Resource("/router_tools/router-devices-card.js"),
            Resource("/server_tools/server-overview.js"),
        ],
        versions={"thomasloven/lovelace-auto-entities": "1.16.1"},
    )
    result.changes = dict.fromkeys(result.entities, 0.2)
    return result


PROBLEM_TEMPLATES = {
    MATTER_TEMPLATE: TemplateUse(
        frozenset(f"sensor.matter_{number}" for number in range(300)),
        time=True,
        result=("sensor.matter_1",),
    )
}


def clean_dashboard() -> Config:
    """Return a dashboard without anything to improve."""
    return {
        "views": [
            {
                "title": "Home",
                "path": "home",
                "type": "sections",
                "badges": [{"type": "entity", "entity": "sensor.outdoor_temperature"}],
                "sections": [
                    {
                        "type": "grid",
                        "cards": [
                            {
                                "type": "heading",
                                "heading": "Living room",
                                "icon": "mdi:sofa",
                            },
                            {
                                "type": "tile",
                                "entity": "light.living_room",
                                "features": [{"type": "light-brightness"}],
                                "grid_options": {"columns": 6},
                            },
                            {"type": "tile", "entity": "climate.living_room"},
                            {
                                "type": "button",
                                "entity": "switch.pump",
                                "tap_action": {
                                    "action": "perform-action",
                                    "perform_action": "switch.toggle",
                                    "target": {"entity_id": "switch.pump"},
                                },
                            },
                            {
                                "type": "conditional",
                                "conditions": [
                                    {"entity": "binary_sensor.door", "state": "on"}
                                ],
                                "card": {
                                    "type": "tile",
                                    "entity": "binary_sensor.door",
                                },
                            },
                        ],
                    },
                    {
                        "type": "grid",
                        "cards": [
                            {"type": "heading", "heading": "Kitchen"},
                            {
                                "type": "area",
                                "area": "kitchen",
                                "display_type": "compact",
                            },
                            {
                                "type": "history-graph",
                                "entities": ["sensor.outdoor_temperature"],
                                "hours_to_show": 48,
                            },
                            {
                                "type": "statistics-graph",
                                "title": "Year",
                                "entities": ["sensor.outdoor_temperature"],
                                "days_to_show": 365,
                            },
                            {
                                "type": "markdown",
                                "content": "{{ states('sensor.outdoor_temperature') }}",
                            },
                            {"type": "media-control", "entity": "media_player.kitchen"},
                            {
                                "type": "media-control",
                                "entity": "media_player.kitchen_tv",
                            },
                            {
                                "type": "entities",
                                "title": "All",
                                "entities": [
                                    "light.living_room",
                                    {"entity": "switch.pump", "name": "Garden pump"},
                                    {"type": "divider"},
                                ],
                            },
                        ],
                    },
                ],
            }
        ]
    }


def clean_home() -> Snapshot:
    """Return the home for the clean dashboard."""
    return snapshot(
        [
            sensor("sensor.outdoor_temperature", "12.3", "temperature", "°C"),
            entity("light.living_room", "off"),
            entity("climate.living_room", "heat"),
            entity("switch.pump"),
            entity("binary_sensor.door", "off"),
            entity("media_player.kitchen", "idle", "Kitchen"),
            entity("media_player.kitchen_tv", "off", "Kitchen TV"),
        ],
        clean_dashboard(),
        areas={"kitchen": Area("kitchen", "Kitchen")},
    )
