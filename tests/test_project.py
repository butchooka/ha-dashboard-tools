"""Test projects with real dashboards."""

from collections.abc import Callable, Generator
from contextlib import ExitStack
from copy import deepcopy
from datetime import timedelta
from typing import Any

from freezegun import freeze_time
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.typing import MockHAClientWebSocket

from custom_components.dashboard_tools.board import DECISIONS_PATH, REPORT_PATH
from custom_components.dashboard_tools.const import DOMAIN
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.walk import walk
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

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


# The report of a check


MISSING = "Missing entity: light.gone"


def with_problems() -> Config:
    """Return the dashboard with two findings: a fixed color, and a lost entity."""
    source = deepcopy(HOME)
    cards = source["views"][0]["sections"][0]["cards"]
    cards[2]["color"] = "red"
    cards.append({"type": "tile", "entity": "light.gone"})
    return source


def buttons(config: Config, icon: str) -> dict[str, Config]:
    """Return what the buttons in the report do, by the heading above them."""
    result, title = {}, ""
    for section in view(config, REPORT_PATH)["sections"]:
        for card in section["cards"]:
            title = card.get("heading") or title
            for badge in card.get("badges", ()):
                if badge["icon"] == icon:
                    result[title] = badge["tap_action"]
    return result


async def press(hass: HomeAssistant, action: Config) -> None:
    """Do what a button in the report does."""
    domain, _, name = action["perform_action"].partition(".")
    await hass.services.async_call(domain, name, action["data"], blocking=True)
    await hass.async_block_till_done()


async def test_accept_a_finding(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the buttons to edit, to accept, and to show a finding again."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    entry = await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    missing = "Missing entity: light.gone"
    edit = buttons(new, "mdi:pencil")[missing]
    assert edit["navigation_path"] == f"/{SOURCE}/home?edit=1"
    assert "section 1, card 7" in str(view(new, REPORT_PATH))
    assert "light.gone" not in str(view(new, "home"))

    await press(hass, buttons(new, "mdi:check")[missing])
    new = await read_dashboard(hass, TARGET)
    assert missing not in buttons(new, "mdi:check")
    assert "| Accepted or postponed | 1 |" in str(view(new, REPORT_PATH))
    # Everything stays as it is, and there is nothing to decide any more.
    assert "light.gone" in str(view(new, "home"))
    assert not any("light.gone" in state.name for state in hass.states.async_all())

    # It is also accepted for the next project.
    subentry = next(iter(entry.subentries.values()))
    hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
    await hass.async_block_till_done()
    await save_dashboard(client, TARGET, {"views": []})
    await create_project(hass, client, "check", entry)
    new = await read_dashboard(hass, TARGET)
    assert "| Accepted or postponed | 1 |" in str(view(new, REPORT_PATH))
    await press(hass, buttons(new, "mdi:undo")["Accepted or postponed"])
    new = await read_dashboard(hass, TARGET)
    assert missing in buttons(new, "mdi:check")
    assert await read_dashboard(hass, SOURCE) == source


async def test_accept_without_success(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that nothing is accepted if the report cannot show it."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    action = next(iter(buttons(new, "mdi:check").values()))
    new["views"][0]["title"] = "My own title"
    await save_dashboard(client, TARGET, new)
    with pytest.raises(HomeAssistantError):
        await press(hass, action)
    assert not entry.runtime_data.store.accepted[SOURCE]
    action["data"]["project"] = "other"
    with pytest.raises(ServiceValidationError):
        await press(hass, action)


async def test_check_again(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test the button after a correction in the original."""
    await save_dashboard(client, SOURCE, with_problems())
    await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    assert "Missing entity: light.gone" in buttons(new, "mdi:check")
    await save_dashboard(client, SOURCE, HOME)
    tiles = view(new, REPORT_PATH)["sections"][0]["cards"]
    action = tiles[-1]["tap_action"]
    await hass.services.async_call("button", "press", action["target"], blocking=True)
    await hass.async_block_till_done()
    new = await read_dashboard(hass, TARGET)
    assert "Missing entity: light.gone" not in buttons(new, "mdi:check")


async def test_accept_in_the_dialog(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that a check is also possible without a new dashboard."""
    await save_dashboard(client, SOURCE, with_problems())
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "accept")
    options = assistant.options("accepted")
    label = "Errors: Missing entity: light.gone – Home > tile "
    chosen = next(item for item in options if item["label"].startswith(label))
    await assistant.submit({"accepted": [chosen["value"]]})
    assert assistant.result["step_id"] == "result"
    assert "| Accepted or postponed | 1 |" in assistant.texts["summary"]
    assert "light.gone" not in assistant.texts["details"]
    # The YAML to copy leaves it as it is, too.
    await assistant.submit("yaml", {"address": "example-copy"})
    schema = assistant.result["data_schema"].schema
    (code,) = [key.description["suggested_value"] for key in schema]
    assert "light.gone" in str(code)
    await assistant.submit({})
    await assistant.submit("accept", {"accepted": [item["value"] for item in options]})
    assert "target" not in assistant.result["menu_options"]
    await assistant.submit("accept", {"accepted": []})
    assert "Accepted or" not in assistant.texts["summary"]


async def test_file_of_the_first_version(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    hass_storage: dict[str, Any],
) -> None:
    """Test that answers from before the accepted findings are not lost."""
    entry = await create_project(hass, client)
    await choose(hass, decisions(hass)["Area card"], "b")
    assert await hass.config_entries.async_unload(entry.entry_id)
    file = hass_storage[DOMAIN]
    hass_storage[DOMAIN] = {**file, "version": 1, "data": file["data"]["projects"]}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert decisions(hass)["Area card"].state == "b"


async def test_accepted_findings_of_the_second_version(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    hass_storage: dict[str, Any],
) -> None:
    """Test the file from before there were notes."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    await press(hass, buttons(new, "mdi:check")[MISSING])
    assert await hass.config_entries.async_unload(entry.entry_id)
    file = hass_storage[DOMAIN]
    data = {
        "projects": file["data"]["projects"],
        "accepted": {SOURCE: list(file["data"]["accepted"][SOURCE])},
    }
    hass_storage[DOMAIN] = {**file, "version": 2, "data": data}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (item,) = entry.runtime_data.store.active(SOURCE).values()
    assert (item.note, item.until) == ("", None)


@pytest.fixture
def stop_the_clock() -> Generator[Callable[[], FrozenDateTimeFactory]]:
    """Return a function to stop the clock, because the measurement needs it."""
    with ExitStack() as stack:
        yield lambda: stack.enter_context(freeze_time(dt_util.utcnow()))


async def pass_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, **time: float
) -> None:
    """Continue later."""
    freezer.tick(timedelta(**time))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_check_after_saving_the_original(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    stop_the_clock: Callable[[], FrozenDateTimeFactory],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that the report follows the original, but never overwrites anything."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    entry = await create_project(hass, client, "check")
    freezer = stop_the_clock()
    await pass_time(hass, freezer, seconds=10)
    before = await read_dashboard(hass, TARGET)
    assert MISSING in buttons(before, "mdi:check")

    await save_dashboard(client, SOURCE, HOME)
    await pass_time(hass, freezer, seconds=3)
    # Another change in the meantime starts the time again.
    await save_dashboard(client, SOURCE, HOME)
    await pass_time(hass, freezer, seconds=3)
    assert await read_dashboard(hass, TARGET) == before
    await pass_time(hass, freezer, seconds=3)
    new = await read_dashboard(hass, TARGET)
    assert MISSING not in buttons(new, "mdi:check")

    new["views"][0]["title"] = "My own title"
    await save_dashboard(client, TARGET, new)
    await save_dashboard(client, SOURCE, source)
    await pass_time(hass, freezer, seconds=10)
    assert await read_dashboard(hass, TARGET) == new
    assert "ERROR" not in caplog.text

    # Nothing happens after the end.
    await save_dashboard(client, SOURCE, HOME)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await pass_time(hass, freezer, seconds=10)
    assert await read_dashboard(hass, TARGET) == new


async def test_apply_to_the_original(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test to change the original, and to take the changes back one by one."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    actions = buttons(new, "mdi:auto-fix")
    assert actions[MISSING]["confirmation"]["text"]
    await press(hass, actions[MISSING])
    first = await read_dashboard(hass, SOURCE)
    assert "light.gone" not in str(first)
    # Only this suggestion, nothing else changes.
    cards = source["views"][0]["sections"][0]["cards"]
    assert first["views"][0]["sections"][0]["cards"] == cards[:-1]
    assert first["views"][1] == source["views"][1]

    new = await read_dashboard(hass, TARGET)
    assert MISSING not in buttons(new, "mdi:check")
    await press(hass, buttons(new, "mdi:auto-fix")["Fixed colors"])
    assert "red" not in str(await read_dashboard(hass, SOURCE))
    for expected in (first, source):
        new = await read_dashboard(hass, TARGET)
        await press(hass, buttons(new, "mdi:undo")["Applied to the original"])
        assert await read_dashboard(hass, SOURCE) == expected
    new = await read_dashboard(hass, TARGET)
    assert not buttons(new, "mdi:undo")
    assert MISSING in buttons(new, "mdi:check")


async def test_undo_keeps_other_changes(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that nothing gets lost which the user has changed afterwards."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    await press(
        hass, buttons(await read_dashboard(hass, TARGET), "mdi:auto-fix")[MISSING]
    )
    undo = buttons(await read_dashboard(hass, TARGET), "mdi:undo")
    action = undo["Applied to the original"]
    (project,) = entry.runtime_data.projects.values()

    # The same view
    current = await read_dashboard(hass, SOURCE)
    changed = deepcopy(current)
    changed["views"][0]["title"] = "Changed"
    await save_dashboard(client, SOURCE, changed)
    with pytest.raises(HomeAssistantError) as info:
        await press(hass, action)
    assert info.value.translation_key == "undo_impossible"
    assert await read_dashboard(hass, SOURCE) == changed
    await project.async_write()
    new = await read_dashboard(hass, TARGET)
    assert "Applied to the original" not in buttons(new, "mdi:undo")
    assert "cannot be taken back" in str(view(new, REPORT_PATH))

    # Another view
    changed = deepcopy(current)
    changed["views"][1]["title"] = "Changed"
    await save_dashboard(client, SOURCE, changed)
    await press(hass, action)
    result = await read_dashboard(hass, SOURCE)
    assert result["views"][0] == with_problems()["views"][0]
    assert result["views"][1]["title"] == "Changed"


async def test_apply_without_success(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the original stays if something is not as expected."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    await create_project(hass, client, "check")
    new = await read_dashboard(hass, TARGET)
    action = buttons(new, "mdi:auto-fix")[MISSING]
    old = {**action, "data": {**action["data"], "finding": "other"}}
    with pytest.raises(HomeAssistantError) as info:
        await press(hass, old)
    assert info.value.translation_key == "finding_missing"
    # Without a report, nobody could take the change back.
    new["views"][0]["title"] = "My own title"
    await save_dashboard(client, TARGET, new)
    with pytest.raises(HomeAssistantError) as info:
        await press(hass, action)
    assert info.value.translation_key == "target_changed"
    assert await read_dashboard(hass, SOURCE) == source


async def test_postpone_a_finding(
    hass: HomeAssistant,
    client: MockHAClientWebSocket,
    stop_the_clock: Callable[[], FrozenDateTimeFactory],
) -> None:
    """Test that a finding comes back on its own."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    freezer = stop_the_clock()
    new = await read_dashboard(hass, TARGET)
    await press(hass, buttons(new, "mdi:clock-outline")[MISSING])
    new = await read_dashboard(hass, TARGET)
    assert MISSING not in buttons(new, "mdi:check")
    assert "Postponed until " in str(view(new, REPORT_PATH))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await pass_time(hass, freezer, days=29)
    assert MISSING not in buttons(await read_dashboard(hass, TARGET), "mdi:check")
    await pass_time(hass, freezer, days=1, minutes=1)
    assert MISSING in buttons(await read_dashboard(hass, TARGET), "mdi:check")


async def test_notes(hass: HomeAssistant, client: MockHAClientWebSocket) -> None:
    """Test the dialog for a single finding."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    subentry = next(iter(entry.subentries.values()))

    async def edit(**values: Any) -> dict[str, Any]:
        """Change the finding, and return what the form had suggested."""
        assistant = Assistant(hass, entry)
        await assistant.start(
            "findings", source="reconfigure", subentry_id=subentry.subentry_id
        )
        value = next(
            item["value"]
            for item in assistant.options("finding")
            if MISSING in item["label"]
        )
        await assistant.submit({"finding": value})
        assert MISSING in assistant.texts["finding"]
        schema = assistant.result["data_schema"].schema
        before = {str(key): key.default() for key in schema if str(key) != "note"}
        before["note"] = next(
            key.description["suggested_value"] for key in schema if str(key) == "note"
        )
        await assistant.submit(values)
        assert assistant.result["reason"] == "finding_saved"
        await hass.async_block_till_done()
        return before

    first = await edit(state="accepted", days=30, note="Comes in spring\n- really")
    assert first == {"state": "accepted", "days": 30, "note": ""}
    report = view(await read_dashboard(hass, TARGET), REPORT_PATH)
    assert "> Comes in spring\\n> - really" in str(report)
    second = await edit(state="snoozed", days=7, note="Later")
    assert second["note"] == "Comes in spring\n- really"
    (item,) = entry.runtime_data.store.active(SOURCE).values()
    assert item.note == "Later"
    assert item.until
    third = await edit(state="open", days=7)
    assert third["state"] == "snoozed"
    assert not entry.runtime_data.store.active(SOURCE)


async def test_no_findings_to_edit(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the dialog after everything was corrected."""
    await save_dashboard(client, SOURCE, with_problems())
    entry = await create_project(hass, client, "check")
    tile = {"type": "tile", "entity": "light.kitchen"}
    section = {"type": "grid", "cards": [tile]}
    clean = {"title": "Home", "path": "home", "type": "sections", "sections": [section]}
    await save_dashboard(client, SOURCE, {"views": [clean]})
    subentry = next(iter(entry.subentries.values()))
    assistant = Assistant(hass, entry)
    await assistant.start(
        "findings", source="reconfigure", subentry_id=subentry.subentry_id
    )
    assert assistant.result["reason"] == "no_findings"
