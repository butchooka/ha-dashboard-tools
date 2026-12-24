"""Test the assistant."""

import json
from typing import Any
from unittest.mock import patch

from pytest_homeassistant.typing import MockHAClientWebSocket

from custom_components.dashboard_tools.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, FlowType
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from .common import (
    HOME,
    SOURCE,
    TARGET,
    Assistant,
    add_resource,
    create_dashboard,
    read_dashboard,
    save_dashboard,
    setup_entry,
    with_problems,
)

EMPTY_VIEW = {"views": [{"title": "Home"}]}
# What Home Assistant saves for "New dashboard from scratch"
NEW_HEADING = {"type": "heading", "heading": "Neuer Abschnitt"}
NEW_SECTION = {"type": "grid", "cards": [NEW_HEADING]}
NEW_DASHBOARD = {"views": [{"type": "sections", "sections": [NEW_SECTION]}]}


async def test_first_setup(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test that the first project starts right after the setup."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Dashboard Tools"
    flow_type, flow_id = result["next_flow"]
    assert flow_type is FlowType.CONFIG_SUBENTRIES_FLOW
    assert hass.config_entries.subentries.async_get(flow_id)["step_id"] == "user"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["reason"] == "single_instance_allowed"


async def test_selection(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test which dashboards can be checked or written."""
    await save_dashboard(client, SOURCE, with_problems())
    await create_dashboard(client, "example-map", "Map", {"strategy": {"type": "map"}})
    await create_dashboard(client, "example-first", "New home", EMPTY_VIEW)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start()
    # Neither the generated one nor the empty ones
    assert assistant.options("source") == [{"value": SOURCE, "label": "Example home"}]
    assert assistant.options("goal") == ["check", "native", "mushroom", "bubble"]
    await assistant.submit({"source": SOURCE, "goal": "check"}, "target")
    # Two with the same title need their address.
    assert assistant.options("target") == [
        {"value": TARGET, "label": f"New home ({TARGET})"},
        {"value": "example-first", "label": "New home (example-first)"},
    ]


async def test_cards_are_not_installed(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the way to the marketplace."""
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "bubble"})
    assert assistant.result["step_id"] == "card_missing"
    assert assistant.texts["name"] == "Bubble Card"
    assert "owner=Clooos&repository=Bubble-Card" in assistant.texts["link"]
    await assistant.submit("user")
    assert assistant.result["step_id"] == "user"
    schema = assistant.result["data_schema"].schema
    suggested = {str(key): key.description["suggested_value"] for key in schema}
    assert suggested == {"source": SOURCE, "goal": "bubble"}

    await add_resource(client, "/local/community/Bubble-Card/bubble-card.js?tag=1")
    await assistant.submit({"source": SOURCE, "goal": "bubble"})
    assert assistant.result["step_id"] == "result"


async def test_installed_by_version(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the entity of the marketplace is enough."""
    hass.states.async_set(
        "update.mushroom",
        "off",
        {
            "installed_version": "5.5.0",
            "release_url": "https://github.com/piitaya/lovelace-mushroom/releases/v5.5.0",
        },
    )
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "mushroom"})
    assert assistant.result["step_id"] == "result"
    assert "| Views | 2 |" in assistant.texts["summary"]
    assert "| Entities in the new dashboard | 10 / 10 |" in assistant.texts["summary"]
    assert assistant.result["menu_options"] == ["target", "yaml", "details", "user"]
    await assistant.submit("details")
    assert "**Area card** – Home > area" in assistant.texts["details"]
    await assistant.submit("result", "target")
    assert assistant.result["step_id"] == "target"


async def test_nothing_to_do(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test a dashboard which already is as it should be."""
    tile = {"type": "tile", "entity": "light.kitchen"}
    section = {"type": "grid", "cards": [tile]}
    view = {"title": "Home", "path": "home", "type": "sections", "sections": [section]}
    await save_dashboard(client, SOURCE, {"views": [view]})
    assistant = Assistant(hass, await setup_entry(hass))
    for goal, text in (
        ("check", "No findings. This dashboard is in good shape."),
        ("native", "There is nothing to convert."),
    ):
        await assistant.start({"source": SOURCE, "goal": goal})
        assert assistant.result["menu_options"] == ["user"]
        assert assistant.texts["summary"] == text


async def test_no_empty_dashboard(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the explanation how to create one."""
    await save_dashboard(client, SOURCE, with_problems())
    await save_dashboard(client, TARGET, HOME)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "target")
    assert assistant.result["step_id"] == "no_target"
    assert assistant.texts["hint"] == ""
    await assistant.submit("target")
    assert assistant.result["step_id"] == "no_target"
    assert "No empty dashboard found yet" in assistant.texts["hint"]
    # The hint only belongs to a repeated search.
    await assistant.submit("result", "target")
    assert assistant.texts["hint"] == ""
    await create_dashboard(client, "example-third", "Third")
    await assistant.submit("target")
    assert assistant.options("target") == [{"value": "example-third", "label": "Third"}]
    await save_dashboard(client, "example-third", EMPTY_VIEW)
    await assistant.submit({"target": "example-third"})
    assert assistant.result["type"] is FlowResultType.CREATE_ENTRY
    assert assistant.result["title"] == "Example home: check"


async def test_new_dashboard_from_scratch(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the heading of a new dashboard does not count as a card."""
    await save_dashboard(client, SOURCE, with_problems())
    await save_dashboard(client, TARGET, NEW_DASHBOARD)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start()
    assert assistant.options("source") == [{"value": SOURCE, "label": "Example home"}]
    await assistant.submit({"source": SOURCE, "goal": "check"}, "target")
    await assistant.submit({"target": TARGET})
    assert assistant.result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len((await read_dashboard(hass, TARGET))["views"]) == 4


async def test_yaml(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test the code to copy, for which nothing is written."""
    await add_resource(client, "/local/community/Bubble-Card/bubble-card.js")
    entry = await setup_entry(hass)
    assistant = Assistant(hass, entry)
    await assistant.start({"source": SOURCE, "goal": "bubble"}, "yaml")
    assert _suggested(assistant, "address") == TARGET
    for address, error in (
        ("My home", "invalid_address"),
        ("", "invalid_address"),
        (f"/{SOURCE}/kitchen", "original_address"),
    ):
        await assistant.submit({"address": address})
        assert assistant.result["errors"] == {"address": error}
        assert _suggested(assistant, "address") == address
    # A link to a view is fine, and the dashboard does not have to exist.
    await assistant.submit({"address": "https://example.com/my-home/0?edit=1"})
    assert assistant.result["step_id"] == "yaml_code"
    assert assistant.texts["link"] == "/my-home"
    config = _suggested(assistant, "code")
    assert [view["title"] for view in config["views"]] == ["Home", "Kitchen"]
    assert f"/{SOURCE}" not in str(config)
    assert "custom:bubble-card" in str(config)
    # The dialog has to be able to send it.
    json.dumps(config)
    await assistant.submit({"code": config})
    assert assistant.result["step_id"] == "result"
    assert not entry.subentries
    assert await read_dashboard(hass, SOURCE) == HOME


async def test_yaml_without_empty_dashboard(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the code is also available if there is nothing to write to."""
    await save_dashboard(client, SOURCE, with_problems())
    await save_dashboard(client, TARGET, HOME)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "target", "yaml")
    assert _suggested(assistant, "address") == ""
    # The original could disappear while the dialog is open.
    with patch(
        "custom_components.dashboard_tools.config_flow.async_analyze",
        side_effect=HomeAssistantError("gone"),
    ):
        await assistant.submit({"address": "my-home"})
    assert assistant.result["reason"] == "failed"


def _suggested(assistant: Assistant, field: str) -> Any:
    """Return what is already in a field."""
    keys = {str(key): key for key in assistant.result["data_schema"].schema}
    return keys[field].description["suggested_value"]


async def test_target_is_used_in_the_meantime(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that a dashboard with cards is never overwritten."""
    await save_dashboard(client, SOURCE, with_problems())
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "target")
    await save_dashboard(client, TARGET, HOME)
    await assistant.submit({"target": TARGET})
    assert assistant.result["step_id"] == "no_target"
    # The same if there is another one
    await create_dashboard(client, "example-third", "Third")
    await create_dashboard(client, "example-fourth", "Fourth")
    await assistant.submit("target")
    await save_dashboard(client, "example-third", HOME)
    await assistant.submit({"target": "example-third"})
    assert [item["value"] for item in assistant.options("target")] == ["example-fourth"]
    for path in (TARGET, "example-third"):
        assert await read_dashboard(hass, path) == HOME


async def test_no_dashboard(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test a home which only has generated dashboards."""
    await save_dashboard(client, SOURCE, {"strategy": {"type": "home"}})
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start()
    assert assistant.result["reason"] == "no_dashboard"


async def test_errors(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test that an unexpected error does not end in an empty dialog."""
    entry = await setup_entry(hass)
    assistant = Assistant(hass, entry)
    with patch(
        "custom_components.dashboard_tools.config_flow.async_analyze",
        side_effect=ValueError("broken"),
    ):
        await assistant.start({"source": SOURCE, "goal": "check"})
    assert assistant.result["reason"] == "failed"
    assert assistant.texts == {"error": "broken"}
    assert await hass.config_entries.async_unload(entry.entry_id)
    await assistant.start()
    assert assistant.result["reason"] == "not_loaded"


async def test_german(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test that the created dashboard has the language of Home Assistant."""
    await save_dashboard(client, SOURCE, with_problems())
    await hass.config.async_update(language="de")
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start(
        {"source": SOURCE, "goal": "check"}, "target", {"target": TARGET}
    )
    assert assistant.result["title"] == "Example home: Prüfung"
    await hass.async_block_till_done()
    titles = [view["title"] for view in (await read_dashboard(hass, TARGET))["views"]]
    assert titles == ["Home", "Kitchen", "Entscheidungen", "Bericht"]
