"""Test what is read from Home Assistant."""

from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator, MockHAClientWebSocket

from custom_components.dashboard_tools import home
from custom_components.dashboard_tools.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    entity_registry as er,
    floor_registry as fr,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.setup import async_setup_component

from .builders import MUSHROOM
from .common import (
    HOME,
    SOURCE,
    TARGET,
    Assistant,
    add_resource,
    read_dashboard,
    save_dashboard,
    setup_entry,
    with_problems,
)


async def test_snapshot(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test the information about entities, devices, and areas."""
    for domain in ("light", "sensor", "switch"):
        assert await async_setup_component(hass, domain, {})
    registry = er.async_get(hass)
    ground = fr.async_get(hass).async_create("Ground floor")
    label = lr.async_get(hass).async_create("Nice")
    areas = ar.async_get(hass)
    kitchen = areas.async_get_area_by_name("Kitchen")
    assert kitchen is not None
    areas.async_update(kitchen.id, floor_id=ground.floor_id)
    registry.async_update_entity("light.kitchen", labels={label.label_id})
    registry.async_update_entity("switch.fountain", icon="mdi:fountain")
    registry.async_update_entity(
        "switch.pump", disabled_by=er.RegistryEntryDisabler.USER
    )
    hass.states.async_remove("switch.pump")

    result = await home.async_snapshot(hass)
    lamp = result.entities["light.kitchen"]
    # The area belongs to the device.
    assert lamp.area == kitchen.id
    assert result.areas[kitchen.id].temperature == "sensor.kitchen_temperature"
    assert result.floors[lamp.floor or ""] == "Ground floor"
    assert [result.labels[item] for item in lamp.labels] == ["Nice"]
    assert result.devices[lamp.device or ""].name == "Kitchen lamp"
    assert lamp.integration == "example"
    assert lamp.available
    # A disabled entity still exists.
    pump = result.entities["switch.pump"]
    assert not pump.has_state
    assert not pump.available
    assert pump.integration == "example"
    assert lamp.config_entry
    # The sun has no unique ID, so there are no details.
    hass.states.async_set("sun.sun", "above_horizon")
    result = await home.async_snapshot(hass)
    assert not result.entities["sun.sun"].registered
    # The usual icons are the ones of the frontend.
    assert result.icon("sensor.outdoor_temperature") == "mdi:thermometer"
    assert result.icon("light.living_room") == "mdi:lightbulb"
    assert result.icon("switch.fountain") == "mdi:fountain"
    assert {item.entity_id for item in result.in_area(kitchen.id)} == {
        "light.kitchen",
        "sensor.kitchen_humidity",
        "sensor.kitchen_temperature",
    }


async def test_loading_returns_a_copy(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that nobody can change a dashboard by accident."""
    config = await home.async_load(hass, SOURCE)
    assert config == HOME
    config["views"][0]["sections"][0]["cards"].clear()
    assert await read_dashboard(hass, SOURCE) == HOME
    assert await home.async_load(hass, TARGET) == {"views": []}
    assert await home.async_load(hass, "example-gone") is None


async def test_dashboards_from_yaml(
    hass: HomeAssistant, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """Test that these can only be read."""
    file = tmp_path / "example.yaml"
    file.write_text(
        "views:\n  - title: Home\n    cards:\n      - type: tile\n"
        "        entity: light.kitchen\n"
    )
    dashboards = {
        "example-yaml": {"mode": "yaml", "title": "YAML", "filename": str(file)},
        "example-missing": {
            "mode": "yaml",
            "title": "Missing",
            "filename": str(tmp_path / "missing.yaml"),
        },
    }
    assert await async_setup_component(
        hass, "lovelace", {"lovelace": {"dashboards": dashboards}}
    )
    found = {item.path: item for item in await home.async_list(hass)}
    # The fallback without a path is not a dashboard.
    assert set(found) == {"example-yaml", "example-missing"}
    assert not found["example-yaml"].editable
    assert not found["example-yaml"].empty
    assert found["example-missing"].empty


def test_is_empty() -> None:
    """Test that only an untouched dashboard is empty."""
    heading = {"type": "heading", "heading": "New section"}

    def dashboard(*cards: dict[str, Any], **view: Any) -> dict[str, Any]:
        section = {"type": "grid", "cards": list(cards)}
        return {"views": [{"type": "sections", "sections": [section], **view}]}

    assert home.is_empty({})
    assert home.is_empty({"views": [{"title": "Home"}]})
    assert home.is_empty(dashboard())
    assert home.is_empty(dashboard(heading))
    assert not home.is_empty(dashboard(heading, heading))
    assert not home.is_empty(dashboard({**heading, "icon": "mdi:sofa"}))
    assert not home.is_empty(dashboard({"type": "tile", "entity": "light.kitchen"}))
    assert not home.is_empty(dashboard(heading, badges=["light.kitchen"]))
    assert not home.is_empty({"views": dashboard(heading)["views"] * 2})
    assert not home.is_empty({"views": [{"cards": [heading]}]})


async def test_resources(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test the addresses of files with cards."""
    urls = ["/hacsfiles/example/example.js?tag=1", "/some_integration/card.js"]
    for url in urls:
        await add_resource(client, url)
    assert (await home.async_snapshot(hass)).resources == urls


@pytest.mark.parametrize(
    ("version", "outdated"),
    [(MUSHROOM.checked_version, False), (MUSHROOM.below_version, True)],
)
async def test_new_version_of_a_card(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    version: str,
    outdated: bool,
) -> None:
    """Test the hint if the rules are too old."""
    hass.states.async_set(
        "update.mushroom",
        "off",
        {
            "installed_version": version,
            "release_url": "https://github.com/piitaya/lovelace-mushroom/releases",
        },
    )
    entry = await setup_entry(hass)
    issues = ir.async_get(hass)
    issue = issues.async_get_issue(DOMAIN, "rules_outdated_mushroom")
    assert bool(issue) == outdated
    if issue:
        assert issue.translation_placeholders == {
            "name": "Mushroom",
            "version": version,
            "checked": MUSHROOM.checked_version,
        }
        # It disappears together with its reason.
        hass.states.async_remove("update.mushroom")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert not issues.async_get_issue(DOMAIN, "rules_outdated_mushroom")


async def test_diagnostics(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test the file for a bug report."""
    await save_dashboard(client, SOURCE, with_problems())
    assert await async_setup_component(hass, "diagnostics", {})
    entry = await setup_entry(hass)
    assistant = Assistant(hass, entry)
    await assistant.start(
        {"source": SOURCE, "goal": "check"}, "target", {"target": TARGET}
    )
    await hass.async_block_till_done()
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert result["rules"]["mushroom"]["checked"] == MUSHROOM.checked_version
    (project,) = result["projects"]
    assert project["data"] == {"source": SOURCE, "goal": "check", "target": TARGET}
    assert project["pending"] is False
