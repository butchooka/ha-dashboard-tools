"""Test the solutions of findings: advice, code to copy, and direct changes."""

from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed
from pytest_homeassistant.typing import MockHAClientWebSocket
import yaml

from custom_components.dashboard_tools.board import REPORT_PATH
from custom_components.dashboard_tools.checks import Checker, TemplateUse
from custom_components.dashboard_tools.findings import Finding, Kind, apply, snippets_of
from custom_components.dashboard_tools.helpers import template_helper
from custom_components.dashboard_tools.report import to_yaml
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Snapshot
from custom_components.dashboard_tools.walk import get, walk
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component

from .builders import (
    MATTER_TEMPLATE,
    PROBLEM_TEMPLATES,
    RULES,
    TILES,
    auto_entities,
    entity,
    problem_dashboard,
    problem_home,
    sensor,
    snapshot,
)
from .common import SOURCE, Assistant, read_dashboard, save_dashboard, setup_entry
from .test_project import create_project, view, with_problems


def one_view(*cards: Config) -> Config:
    """Return a dashboard with a view of the old layout."""
    return {"views": [{"title": "Home", "path": "home", "cards": list(cards)}]}


def find(key: str, dashboard: Config, home: Snapshot, templates: Any = None) -> Finding:
    """Return the only finding of a kind."""
    findings = Checker(dashboard, home, RULES, templates or {}).run()
    (finding,) = [item for item in findings if item.key == key]
    return finding


def test_effect_of_a_translated_word() -> None:
    """Test that the finding names what is wrong at the moment."""
    rule = {"entity_id": "switch.*_access", "options": {"type": "tile"}}
    states = [
        entity("switch.phone_access"),
        entity("switch.tv_access", "unavailable", "TV access"),
    ]
    for word, count in (("Nicht verfügbar", 1), ("unavailable", 0)):
        dashboard = one_view(auto_entities(rule, exclude=[{"state": word}], **TILES))
        home = snapshot(states, dashboard)
        findings = Checker(dashboard, home, RULES).run()
        assert sum(item.key == "state_word" for item in findings) == count
    dashboard = one_view(
        auto_entities(rule, exclude=[{"state": "Nicht verfügbar"}], **TILES)
    )
    finding = find("state_word", dashboard, snapshot(states, dashboard))
    (advice,) = finding.advice
    assert (advice.key, advice.placeholders) == (
        "wrongly_shown",
        {"entities": "TV access"},
    )
    # The card has a condition of its own for the displayed word.
    dashboard = one_view(
        auto_entities(rule, exclude=[{"state_translated": "Nicht verfügbar"}], **TILES)
    )
    findings = Checker(dashboard, snapshot(states, dashboard), RULES).run()
    assert "state_word" not in {item.key for item in findings}

    # The other way round, and an accepted finding stays the same in any state.
    dashboard = one_view(auto_entities({**rule, "state": "Ein"}, **TILES))
    before = find("state_word", dashboard, snapshot(states, dashboard))
    assert before.advice[0].key == "wrongly_hidden"
    states[0] = entity("switch.phone_access", "off")
    after = find("state_word", dashboard, snapshot(states, dashboard))
    assert not after.advice
    assert after.fingerprint == before.fingerprint


def test_solution_for_many_filters() -> None:
    """Test that every filter card is mentioned, and what can be replaced."""
    dashboard, home = problem_dashboard(), problem_home()
    findings = Checker(dashboard, home, RULES, PROBLEM_TEMPLATES).run()
    (load,) = [item for item in findings if item.key == "filter_load"]
    assert len(load.advice) == sum(int(place.title) for place in load.places)
    keys = [advice.key for advice in load.advice]
    assert {"filter_replace", "filter_template"} <= set(keys)
    assert len(load.edits) == keys.count("filter_replace")
    indexes = {place.index for place in load.places}
    assert {path[1] for path, _ in load.edits} <= indexes
    new = apply(dashboard, load.edits)
    left = [node for node in walk(new) if node.type == "custom:auto-entities"]
    old = [node for node in walk(dashboard) if node.type == "custom:auto-entities"]
    assert len(left) < len(old)


def test_code_is_the_same_as_the_change() -> None:
    """Test that a change by hand has the same result as the button."""
    dashboard, home = problem_dashboard(), problem_home()
    findings = Checker(dashboard, home, RULES, PROBLEM_TEMPLATES).run()
    kinds = set()
    for finding in findings:
        snippets = snippets_of(dashboard, finding)
        assert bool(snippets) == bool(finding.edits)
        kinds |= {snippet.kind for snippet in snippets}
        if any(item.kind is Kind.SEVERAL for item in snippets):
            continue
        new = problem_dashboard()
        for snippet in reversed(snippets):
            path = snippet.place.path
            if snippet.kind is Kind.REMOVE:
                del get(new, path[:-1])[path[-1]]
            else:
                get(new, path[:-1])[path[-1]] = yaml.safe_load(to_yaml(snippet.code))
        assert new == apply(dashboard, finding.edits), finding.key
    assert {Kind.CARD, Kind.REMOVE, Kind.VIEW} <= kinds


def test_code_for_nested_cards() -> None:
    """Test that the code belongs to the card which the user can edit."""
    tile = {"type": "tile", "entity": "light.kitchen", "color": "red"}
    stack = {"type": "vertical-stack", "cards": [tile, {"type": "clock"}]}
    section = {"type": "grid", "cards": [{"type": "clock"}, stack]}
    dashboard = {"views": [{"path": "a", "type": "sections", "sections": [section]}]}
    home = snapshot([entity("light.kitchen")], dashboard)
    (snippet,) = snippets_of(dashboard, find("fixed_color", dashboard, home))
    assert snippet.place.path == ("views", 0, "sections", 0, "cards", 1)
    assert snippet.code["cards"][0] == {"type": "tile", "entity": "light.kitchen"}


def test_shorter_history() -> None:
    """Test a chart for which there are no statistics."""
    chart = {
        "type": "history-graph",
        "entities": ["binary_sensor.door"],
        "hours_to_show": 168,
    }
    dashboard = one_view(chart)
    home = snapshot([entity("binary_sensor.door")], dashboard)
    finding = find("history_shorter", dashboard, home)
    (snippet,) = snippets_of(dashboard, finding)
    assert snippet.code == {**chart, "hours_to_show": 24}
    assert finding.decision is None


def test_templates_which_need_their_card() -> None:
    """Test that variables of the card are recognized, but not own ones."""
    card = {"type": "markdown", "content": "x"}
    (node,) = walk(one_view(card))
    for template, possible in (
        ("{{ user }}", False),
        ("{{ states(config.entity) }}", False),
        ("{% for entity in states %}{{ entity.name }}{% endfor %}", True),
        ("{{ broken", False),
    ):
        result = template_helper(node, ("content",), template, is_list=False)
        assert (result is not None) is possible, template
    dashboard = one_view({"type": "markdown", "content": "{{ user }}"})
    use = TemplateUse(frozenset(f"sensor.a{number}" for number in range(60)))
    home = snapshot([sensor("sensor.a1", "1", "power", "W")], dashboard)
    finding = find("template_load", dashboard, home, {"{{ user }}": use})
    assert [item.key for item in finding.advice] == ["no_helper"]
    assert not finding.snippets


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_template_helper_works(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test the code for the sensor in Home Assistant."""
    hass.states.async_set("light.one", "on")
    hass.states.async_set("light.two", "off")
    template = (
        "{% set ns = namespace(found=[]) %}\n"
        "{% for entity in states.light if entity.state == 'on' %}\n"
        "  {% set ns.found = ns.found + [entity.entity_id] %}\n"
        "{% endfor %}\n{{ ns.found }}\n"
    )
    card = {
        "type": "custom:auto-entities",
        "card": {"type": "entities", "title": "Lights (> 2 h)"},
        "filter": {"template": template},
    }
    (node, *_) = walk(one_view(card))
    result = template_helper(node, ("filter", "template"), template, is_list=False)
    assert result is not None
    helper, new = result
    text = to_yaml(helper)
    assert "found: |" in text
    assert await async_setup_component(hass, "template", yaml.safe_load(text))
    await hass.async_block_till_done()
    used = Template(new["filter"]["template"], hass)
    # Nothing is known before the first calculation.
    assert used.async_render() == []
    freezer.tick(301)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert used.async_render() == ["light.one"]
    state = hass.states.get("sensor.lights_2_h_dashboard")
    assert state is not None
    assert state.state == "1"
    assert card["filter"] == {"template": template}


def test_code_for_a_template() -> None:
    """Test both steps for the template of a filter."""
    dashboard, home = problem_dashboard(), problem_home()
    finding = find("template_load_time", dashboard, home, PROBLEM_TEMPLATES)
    assert [item.kind for item in finding.snippets] == [Kind.HELPER, Kind.CARD]
    assert MATTER_TEMPLATE in str(finding.snippets[0].code)
    assert "state_attr('sensor." in finding.snippets[1].code["filter"]["template"]


# Dialog and report


def label(assistant: Assistant, text: str) -> str:
    """Return the finding with a text in its name."""
    (found,) = [
        item["value"] for item in assistant.options("finding") if text in item["label"]
    ]
    return found


async def test_solve_in_the_dialog(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test the code, a direct change, and taking it back without a project."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    entry = await setup_entry(hass)
    assistant = Assistant(hass, entry)
    await assistant.start({"source": SOURCE, "goal": "check"}, "details")
    assert "*Suggestion:*" in assistant.texts["details"]
    await assistant.submit("result", "solve")
    await assistant.submit({"finding": label(assistant, "Fixed colors")})
    assert assistant.result["step_id"] == "solution"
    assert assistant.options("action") == ["apply", "back", "accept"]
    assert "Show code editor" in assistant.texts["code"]
    keys = {str(key): key for key in assistant.result["data_schema"].schema}
    code = keys["code"].description["suggested_value"]
    assert code["entity"] == "light.living_room"
    assert "color" not in code
    # Nothing happens without being asked for.
    await assistant.submit({"code": code, "action": "back"})
    assert await read_dashboard(hass, SOURCE) == source
    assert "undo" not in assistant.result["menu_options"]

    await assistant.submit("solve")
    await assistant.submit({"finding": label(assistant, "Fixed colors")})
    await assistant.submit({"action": "apply"})
    assert assistant.result["step_id"] == "result"
    assert "red" not in str(await read_dashboard(hass, SOURCE))
    await assistant.submit("undo")
    assert "Fixed colors" in assistant.texts["title"]
    await assistant.submit({})
    assert assistant.result["step_id"] == "result"
    assert await read_dashboard(hass, SOURCE) == source

    await assistant.submit("solve")
    await assistant.submit({"finding": label(assistant, "Fixed colors")})
    await assistant.submit({"action": "accept"})
    await assistant.submit("solve")
    assert "Fixed colors" not in str(assistant.options("finding"))
    # A card which has to be deleted has no code.
    await assistant.submit({"finding": label(assistant, "light.gone")})
    assert "Delete this card" in assistant.texts["code"]
    assert "code" not in assistant.result["data_schema"].schema
    assert not entry.subentries


async def test_original_changed_while_the_dialog_is_open(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that newer changes are never overwritten."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "solve")
    await assistant.submit({"finding": label(assistant, "Fixed colors")})
    source["views"][1]["title"] = "Changed"
    await save_dashboard(client, SOURCE, source)
    await assistant.submit({"action": "apply"})
    assert assistant.result["errors"] == {"base": "not_applied"}
    assert await read_dashboard(hass, SOURCE) == source


async def test_several_steps_in_the_dialog(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test a finding with more than one card."""
    source = with_problems()
    cards = source["views"][0]["sections"][0]["cards"]
    cards.append({"type": "tile", "entity": "switch.pump", "color": "blue"})
    await save_dashboard(client, SOURCE, source)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "solve")
    await assistant.submit({"finding": label(assistant, "Fixed colors")})
    for number in ("1 / 2", "2 / 2", "1 / 2"):
        assert assistant.texts["code"].startswith(number)
        await assistant.submit({"action": "next"})


async def test_code_in_the_report(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the code is folded, and that its templates stay as they are."""
    source = with_problems()
    cards = source["views"][0]["sections"][0]["cards"]
    cards.append({"type": "markdown", "content": "{{ now() }}", "visibility": None})
    await save_dashboard(client, SOURCE, source)
    await create_project(hass, client, "check")
    report = view(await read_dashboard(hass, "example-new"), REPORT_PATH)
    texts = [
        card["content"]
        for section in report["sections"]
        for card in section["cards"]
        if "<details>" in card.get("content", "")
    ]
    (found,) = [text for text in texts if "type: markdown" in text]
    assert "{{ now() }}" in Template(found, hass).async_render(parse_result=False)
