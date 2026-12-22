"""Test projects with real dashboards."""

from copy import deepcopy
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import MockHAClientWebSocket

from custom_components.dashboard_tools.board import DECISIONS_PATH, REPORT_PATH
from custom_components.dashboard_tools.const import DOMAIN
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.walk import walk
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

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
)


async def create_project(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    goal: str = "mushroom",
    entry: MockConfigEntry | None = None,
) -> MockConfigEntry:
    """Create a project with the dialog."""
    if goal != "check":
        await add_resource(client, f"/hacsfiles/lovelace-{goal}/{goal}-card.js")
    entry = entry or await setup_entry(hass)
    assistant = Assistant(hass, entry)
    await assistant.start(
        {"source": SOURCE, "goal": goal}, "target", {"target": TARGET}
    )
    assert assistant.result["type"] == "create_entry", assistant.result
    await hass.async_block_till_done()
    return entry


def view(config: Config, path: str) -> Config:
    """Return a view."""
    return next(item for item in config["views"] if item.get("path") == path)


def types(config: Config) -> set[str]:
    """Return the types of all cards except for the ones of the tools."""
    views = [
        item
        for item in config["views"]
        if item["path"] not in (DECISIONS_PATH, REPORT_PATH)
    ]
    return {node.type for node in walk({"views": views})}


def decisions(hass: HomeAssistant) -> dict[str, State]:
    """Return the entities for all decisions by their name."""
    prefix = "Example home: Mushroom Decision "
    return {
        state.name.removeprefix(prefix).partition(": ")[2]: state
        for state in hass.states.async_all("select")
    }


async def choose(hass: HomeAssistant, state: State, option: str) -> None:
    """Change an answer."""
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": state.entity_id, "option": option},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_complete_project(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test everything from the dialog to the finished dashboard."""
    entry = await create_project(hass, client)
    assert entry.state is ConfigEntryState.LOADED
    new = await read_dashboard(hass, TARGET)
    paths = ["home", "kitchen", DECISIONS_PATH, REPORT_PATH]
    assert [item["path"] for item in new["views"]] == paths
    assert await read_dashboard(hass, SOURCE) == HOME

    states = decisions(hass)
    assert set(states) == {
        "Heading with badges",
        "Area card",
        "List: entities",
    }
    assert {state.state for state in states.values()} == {"a", "b"}
    assert states["Area card"].attributes["options"] == ["a", "b"]
    # The view with the questions contains exactly these entities.
    section = view(new, DECISIONS_PATH)["sections"]
    shown = {
        card["entity"]
        for part in section
        for card in part["cards"]
        if card["type"] == "tile"
    }
    assert {state.entity_id for state in states.values()} < shown
    button = next(item for item in shown if item.startswith("button."))
    # The questions are only visible as long as they have entities.
    assert [part["visibility"][0]["entity"] for part in section] == [button] * 5
    hidden = section[-1]
    assert hidden["visibility"][0]["state"] == "unknown"
    assert hidden["cards"][1]["tap_action"]["navigation_path"] == f"/{TARGET}/home"

    # The links lead to the new dashboard.
    room = next(
        node.config
        for node in walk({"views": [view(new, "home")]})
        if node.config.get("area")
    )
    assert room["tap_action"]["navigation_path"] == f"/{TARGET}/kitchen"

    # An answer changes the dashboard immediately.
    assert "entities" in types(new)
    await choose(hass, states["List: entities"], "b")
    assert decisions(hass)["List: entities"].state == "b"
    new = await read_dashboard(hass, TARGET)
    assert "entities" not in types(new)
    assert "history-graph" in types(new)

    # The last step removes the questions, the entities, and the project.
    await hass.services.async_call(
        "button", "press", {"entity_id": button}, blocking=True
    )
    await hass.async_block_till_done()
    new = await read_dashboard(hass, TARGET)
    assert [item["path"] for item in new["views"]] == ["home", "kitchen"]
    assert "entities" not in types(new)
    assert not entry.subentries
    assert not er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert await read_dashboard(hass, SOURCE) == HOME


async def test_check(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test a project which only simplifies."""
    source = deepcopy(HOME)
    cards = source["views"][0]["sections"][0]["cards"]
    cards[2]["vertical"] = False
    cards.append({"type": "tile", "entity": "light.gone"})
    await save_dashboard(client, SOURCE, source)
    await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    changed = view(new, "home")["sections"][0]["cards"]
    assert "vertical" not in changed[2]
    assert len(changed) == len(cards) - 1
    # Everything else is a copy, only with other links.
    assert changed[1]["navigation_path"] == f"/{TARGET}/kitchen"
    assert view(new, "kitchen") == source["views"][1]
    text = str(view(new, REPORT_PATH))
    assert "light.gone" in text
    assert "Deprecated as of 2027.1: name" in text
    assert await read_dashboard(hass, SOURCE) == source


async def test_manual_changes_stay(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the dashboard is not overwritten if the user has changed it."""
    entry = await create_project(hass, client)
    new = await read_dashboard(hass, TARGET)
    new["views"][0]["title"] = "My own title"
    await save_dashboard(client, TARGET, new)
    area = decisions(hass)["Area card"]
    with pytest.raises(HomeAssistantError) as info:
        await choose(hass, area, "b")
    assert info.value.translation_key == "target_changed"
    assert decisions(hass)["Area card"].state == "a"
    assert await read_dashboard(hass, TARGET) == new

    # Only if the user asks for it
    subentry = next(iter(entry.subentries.values()))
    assistant = Assistant(hass, entry)
    await assistant.start(source="reconfigure", subentry_id=subentry.subentry_id)
    assert "Area card: **A**" in assistant.texts["answers"]
    await assistant.submit("rewrite")
    assert assistant.result["reason"] == "rewritten"
    new = await read_dashboard(hass, TARGET)
    assert new["views"][0]["title"] == "Home"
    await choose(hass, decisions(hass)["Area card"], "b")
    assert decisions(hass)["Area card"].state == "b"


async def test_dashboard_is_filled_before_the_first_write(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that cards of the user are never overwritten."""
    entry = await setup_entry(hass)
    hass.set_state(CoreState.starting)
    await create_project(hass, client, "check", entry)
    await save_dashboard(client, TARGET, HOME)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert await read_dashboard(hass, TARGET) == HOME
    assert "was changed by hand" in caplog.text


async def test_changed_source(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that new questions get their entities."""
    entry = await create_project(hass, client)
    await choose(hass, decisions(hass)["Area card"], "b")
    source = deepcopy(HOME)
    cards = source["views"][0]["sections"][0]["cards"]
    cards.append({"type": "glance", "entities": ["switch.pump"]})
    await save_dashboard(client, SOURCE, source)
    subentry = next(iter(entry.subentries.values()))
    assistant = Assistant(hass, entry)
    await assistant.start(
        "rewrite", source="reconfigure", subentry_id=subentry.subentry_id
    )
    await hass.async_block_till_done()
    states = decisions(hass)
    assert "List: glance" in states
    assert states["Area card"].state == "b"
    shown = str(view(await read_dashboard(hass, TARGET), DECISIONS_PATH))
    for state in states.values():
        assert state.entity_id in shown


async def test_restart(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    hass_storage: dict[str, Any],
) -> None:
    """Test that answers and entities stay after a restart."""
    entry = await create_project(hass, client)
    await choose(hass, decisions(hass)["Area card"], "b")
    before = await read_dashboard(hass, TARGET)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert decisions(hass)["Area card"].state == "b"
    # There is no reason to write it again.
    assert await read_dashboard(hass, TARGET) == before
    assert DOMAIN in hass_storage

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass_storage
    assert not hass.states.async_all("select")
    # The new dashboard belongs to the user, but nobody can answer questions any more.
    paths = [item["path"] for item in (await read_dashboard(hass, TARGET))["views"]]
    assert paths == ["home", "kitchen"]


async def test_finish_with_the_dialog(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the other way to finish a project."""
    entry = await create_project(hass, client)
    subentry = next(iter(entry.subentries.values()))
    assistant = Assistant(hass, entry)
    await assistant.start(
        "finish", {}, source="reconfigure", subentry_id=subentry.subentry_id
    )
    assert assistant.result["reason"] == "finished"
    await hass.async_block_till_done()
    assert not entry.subentries
    paths = [item["path"] for item in (await read_dashboard(hass, TARGET))["views"]]
    assert paths == ["home", "kitchen"]


async def test_missing_dashboards(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test what happens after a dashboard was deleted."""
    entry = await create_project(hass, client)
    area = decisions(hass)["Area card"]
    for path, key in ((SOURCE, "source_missing"), (TARGET, "target_missing")):
        await client.send_json_auto_id(
            {
                "type": "lovelace/dashboards/delete",
                "dashboard_id": path.replace("-", "_"),
            }
        )
        assert (await client.receive_json())["success"]
        with pytest.raises(HomeAssistantError) as info:
            await choose(hass, area, "b")
        assert info.value.translation_key == key
        assert info.value.translation_placeholders == {"dashboard": path}
    # The project can be removed anyway.
    subentry = next(iter(entry.subentries.values()))
    hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert "Error" not in caplog.text


async def test_two_projects(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test two projects for the same source."""
    entry = await create_project(hass, client)
    await create_dashboard(client, "example-second", "Second")
    assistant = Assistant(hass, entry)
    await assistant.start()
    # The result of the first one cannot be the source of another one.
    assert [item["value"] for item in assistant.options("source")] == [SOURCE]
    await assistant.submit({"source": SOURCE, "goal": "native"})
    await assistant.start({"source": SOURCE, "goal": "check"}, "target")
    assert [item["value"] for item in assistant.options("target")] == ["example-second"]
    await assistant.submit({"target": "example-second"})
    await hass.async_block_till_done()
    assert len(entry.subentries) == 2
    first = await read_dashboard(hass, TARGET)
    second = await read_dashboard(hass, "example-second")
    assert "custom:mushroom-light-card" in types(first)
    assert types(second) == types(HOME)
