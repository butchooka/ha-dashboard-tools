"""Helpers for tests with a running Home Assistant."""

from copy import deepcopy
from typing import Any

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import MockHAClientWebSocket

from custom_components.dashboard_tools.const import DOMAIN
from custom_components.dashboard_tools.rules import Config
from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)

SOURCE = "example-home"
TARGET = "example-new"

# A small dashboard with something for every kind of decision
HOME: Config = {
    "title": "Example",
    "views": [
        {
            "title": "Home",
            "path": "home",
            "type": "sections",
            "badges": [
                {"type": "entity", "entity": "sensor.outdoor_temperature"},
                "person.example",
            ],
            "sections": [
                {
                    "type": "grid",
                    "cards": [
                        {
                            "type": "heading",
                            "heading": "Rooms",
                            "badges": [
                                {"type": "entity", "entity": "sensor.kitchen_humidity"}
                            ],
                        },
                        {
                            "type": "area",
                            "area": "kitchen",
                            "display_type": "compact",
                            "navigation_path": f"/{SOURCE}/kitchen",
                        },
                        {
                            "type": "tile",
                            "entity": "light.living_room",
                            "name": "Ceiling",
                            "features": [{"type": "light-brightness"}],
                            "tap_action": {"action": "toggle"},
                        },
                        {
                            "type": "tile",
                            "entity": "cover.living_room",
                            "features": [{"type": "cover-open-close"}],
                        },
                        {
                            "type": "tile",
                            "entity": "climate.living_room",
                            "features": [
                                {"type": "target-temperature"},
                                {"type": "climate-hvac-modes", "style": "icons"},
                            ],
                        },
                        {
                            "type": "entities",
                            "title": "Pumps",
                            "entities": [
                                "switch.pump",
                                {"entity": "switch.fountain", "name": "Fountain"},
                            ],
                        },
                    ],
                }
            ],
        },
        {
            "title": "Kitchen",
            "path": "kitchen",
            "subview": True,
            "type": "sections",
            "sections": [
                {
                    "type": "grid",
                    "cards": [
                        {"type": "tile", "entity": "light.kitchen"},
                        {
                            "type": "history-graph",
                            "entities": ["sensor.kitchen_temperature"],
                        },
                    ],
                }
            ],
        },
    ],
}

STATES: dict[str, tuple[str, dict[str, Any]]] = {
    "sensor.outdoor_temperature": (
        "12.3",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    ),
    "sensor.kitchen_temperature": (
        "21.5",
        {"device_class": "temperature", "unit_of_measurement": "°C"},
    ),
    "sensor.kitchen_humidity": (
        "48",
        {"device_class": "humidity", "unit_of_measurement": "%"},
    ),
    "person.example": ("home", {}),
    "light.living_room": (
        "on",
        {"brightness": 120, "supported_color_modes": ["brightness"]},
    ),
    "light.kitchen": ("off", {"supported_color_modes": ["onoff"]}),
    "cover.living_room": ("open", {"device_class": "blind"}),
    "climate.living_room": ("heat", {"hvac_modes": ["off", "heat", "auto"]}),
    "switch.pump": ("off", {}),
    "switch.fountain": ("on", {}),
}


def with_problems() -> Config:
    """Return the dashboard with two findings: an unknown key, and a lost entity."""
    source = deepcopy(HOME)
    cards = source["views"][0]["sections"][0]["cards"]
    cards[2]["colour"] = "red"
    cards.append({"type": "tile", "entity": "light.gone"})
    return source


async def create_dashboard(
    client: MockHAClientWebSocket,
    path: str,
    title: str,
    config: Config | None = None,
) -> None:
    """Create a dashboard like the user interface does."""
    await client.send_json_auto_id(
        {
            "type": "lovelace/dashboards/create",
            "url_path": path,
            "title": title,
            "mode": "storage",
        }
    )
    response = await client.receive_json()
    assert response["success"], response
    if config is not None:
        await save_dashboard(client, path, config)


async def save_dashboard(
    client: MockHAClientWebSocket, path: str, config: Config
) -> None:
    """Change a dashboard like the user interface does."""
    await client.send_json_auto_id(
        {"type": "lovelace/config/save", "url_path": path, "config": config}
    )
    response = await client.receive_json()
    assert response["success"], response


async def read_dashboard(hass: HomeAssistant, path: str) -> Config:
    """Return a copy of a dashboard."""
    return deepcopy(await hass.data[LOVELACE_DATA].dashboards[path].async_load(False))


async def add_resource(client: MockHAClientWebSocket, url: str) -> None:
    """Add a file with cards."""
    await client.send_json_auto_id(
        {"type": "lovelace/resources/create", "res_type": "module", "url": url}
    )
    response = await client.receive_json()
    assert response["success"], response


def create_home(hass: HomeAssistant) -> None:
    """Create all entities, and a kitchen with a device."""
    areas, devices, entities = (
        ar.async_get(hass),
        dr.async_get(hass),
        er.async_get(hass),
    )
    owner = MockConfigEntry(domain="example")
    owner.add_to_hass(hass)
    kitchen = areas.async_create("Kitchen", icon="mdi:fridge")
    device = devices.async_get_or_create(
        config_entry_id=owner.entry_id,
        identifiers={("example", "kitchen")},
        name="Kitchen lamp",
        manufacturer="Example",
    )
    devices.async_update_device(device.id, area_id=kitchen.id)
    for entity_id, (state, attributes) in STATES.items():
        domain, _, name = entity_id.partition(".")
        in_kitchen = "kitchen" in name
        entities.async_get_or_create(
            domain,
            "example",
            entity_id,
            suggested_object_id=name,
            config_entry=owner if in_kitchen else None,
            device_id=device.id if in_kitchen else None,
            original_name=name.replace("_", " ").title(),
        )
        hass.states.async_set(
            entity_id,
            state,
            {"friendly_name": name.replace("_", " ").title(), **attributes},
        )
    areas.async_update(
        kitchen.id,
        temperature_entity_id="sensor.kitchen_temperature",
        humidity_entity_id="sensor.kitchen_humidity",
    )


async def setup_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Set up the integration without a project."""
    entry = MockConfigEntry(domain=DOMAIN, title="Dashboard Tools")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


class Assistant:
    """A dialog for a project."""

    def __init__(self, hass: HomeAssistant, entry: MockConfigEntry) -> None:
        """Initialize."""
        self._hass = hass
        self._entry = entry
        self.result: dict[str, Any] = {}

    async def start(self, *steps: str | dict[str, Any], **context: Any) -> None:
        """Open the dialog and submit some steps."""
        self.result = dict(
            await self._hass.config_entries.subentries.async_init(
                (self._entry.entry_id, "project"),
                context={"source": SOURCE_USER, **context},
            )
        )
        await self.submit(*steps)

    async def submit(self, *steps: str | dict[str, Any]) -> None:
        """Submit forms, or choose from menus."""
        for step in steps:
            assert self.result["type"] in (FlowResultType.FORM, FlowResultType.MENU)
            await self._configure(
                {"next_step_id": step} if isinstance(step, str) else step
            )
            while self.result["type"] is FlowResultType.SHOW_PROGRESS:
                await self._hass.async_block_till_done()
                await self._configure(None)

    async def _configure(self, user_input: dict[str, Any] | None) -> None:
        self.result = dict(
            await self._hass.config_entries.subentries.async_configure(
                self.result["flow_id"], user_input
            )
        )

    @property
    def texts(self) -> dict[str, str]:
        """Return the values which are inserted into the texts."""
        return self.result["description_placeholders"]

    def options(self, field: str) -> list[Any]:
        """Return what can be chosen in a field."""
        return self.result["data_schema"].schema[field].config["options"]
