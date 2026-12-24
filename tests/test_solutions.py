"""Test the solutions of findings: advice, now and later side by side, and code to copy."""

from pytest_homeassistant.typing import MockHAClientWebSocket
import yaml

from custom_components.dashboard_tools.board import REPORT_PATH
from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.const import Certainty, Effort, Group
from custom_components.dashboard_tools.findings import (
    Finding,
    Kind,
    Row,
    apply,
    rows_of,
    snippets_of,
)
from custom_components.dashboard_tools.report import comparison, to_yaml
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.snapshot import Snapshot
from custom_components.dashboard_tools.walk import get
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from .builders import (
    RULES,
    TILES,
    auto_entities,
    entity,
    problem_dashboard,
    problem_home,
    snapshot,
)
from .common import (
    SOURCE,
    Assistant,
    read_dashboard,
    save_dashboard,
    setup_entry,
    with_problems,
)
from .test_project import create_project, view
from .test_translations import for_dashboards


def one_view(*cards: Config) -> Config:
    """Return a dashboard with a view of the old layout."""
    return {"views": [{"title": "Home", "path": "home", "cards": list(cards)}]}


def find(key: str, dashboard: Config, home: Snapshot) -> Finding:
    """Return the only finding of a kind."""
    findings = Checker(dashboard, home, RULES).run()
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
    assert [(item.key, item.placeholders) for item in finding.advice] == [
        ("matches", {"before": "2", "after": "1"}),
        ("wrongly_shown", {"entities": "TV access"}),
    ]
    assert rows_of(dashboard, finding) == [
        Row("filter > exclude > 1", "state: Nicht verfügbar", "state: unavailable")
    ]
    # The card has a condition of its own for the displayed word.
    dashboard = one_view(
        auto_entities(rule, exclude=[{"state_translated": "Nicht verfügbar"}], **TILES)
    )
    findings = Checker(dashboard, snapshot(states, dashboard), RULES).run()
    assert "state_word" not in {item.key for item in findings}

    # The other way round, and an accepted finding stays the same in any state.
    dashboard = one_view(auto_entities({**rule, "state": "Ein"}, **TILES))
    before = find("state_word", dashboard, snapshot(states, dashboard))
    assert before.advice[1].key == "wrongly_hidden"
    states[0] = entity("switch.phone_access", "off")
    after = find("state_word", dashboard, snapshot(states, dashboard))
    assert [item.key for item in after.advice] == ["matches"]
    assert after.fingerprint == before.fingerprint


def test_code_is_the_same_as_the_change() -> None:
    """Test that a change by hand has the same result as the button."""
    dashboard, home = problem_dashboard(), problem_home()
    findings = Checker(dashboard, home, RULES).run()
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
    assert kinds == {Kind.CARD, Kind.REMOVE}


def test_code_for_nested_cards() -> None:
    """Test that the code belongs to the card which the user can edit."""
    tile = {"type": "tile", "entity": "light.kitchen", "colour": "red"}
    stack = {"type": "vertical-stack", "cards": [tile, {"type": "clock"}]}
    section = {"type": "grid", "cards": [{"type": "clock"}, stack]}
    dashboard = {"views": [{"path": "a", "type": "sections", "sections": [section]}]}
    home = snapshot([entity("light.kitchen")], dashboard)
    (snippet,) = snippets_of(dashboard, find("unknown_key", dashboard, home))
    assert snippet.place.path == ("views", 0, "sections", 0, "cards", 1)
    assert snippet.code["cards"][0] == {"type": "tile", "entity": "light.kitchen"}


def test_now_and_later() -> None:
    """Test every kind of difference between two cards."""
    old = {
        "type": "tile",
        "same": [1],
        "value": "a",
        "old_name": {"x": 1},
        "gone": True,
        "list": ["a", "b", {"c": 1}],
        "deep": [{"key": "a|b"}],
    }
    new = {
        "type": "tile",
        "same": [1],
        "value": "b",
        "new_name": {"x": 1},
        "list": ["a", {"c": 1}],
        "deep": [{"key": "`c`"}],
        "added": [1, 2],
    }
    dashboard = one_view(old, old, {"type": "clock"})
    finding = find_nothing()
    path = ("views", 0, "cards")
    finding.edits = [
        ((*path, 0), lambda card: [new]),
        ((*path, 1), lambda card: [new]),
        ((*path, 2), lambda card: []),
    ]
    finding.rows = rows_of(dashboard, finding)
    assert finding.rows == [
        Row("", "value: a", "value: b", 2),
        Row("", "old_name:", "new_name:", 2),
        Row("", "gone: true", None, 2),
        Row("list", "b", None, 2),
        Row("deep > 1", "key: a|b", "key: `c`", 2),
        Row("", None, "added: [1, 2]", 2),
        Row("", '{"type": "clock"}', None),
    ]
    text = comparison(finding, for_dashboards("en"))
    assert text.startswith("| Place | Now | New |\n|---|---|---|\n")
    # Neither a bar nor a quote breaks the table.
    assert "| deep > 1 (2 ×) | `key: a\\|b` | `key: 'c'` |" in text  # noqa: RUF001
    finding.rows = [Row("", str(number), None) for number in range(10)]
    assert "And 2 more differences." in comparison(finding, for_dashboards("en"))
    finding.rows = []
    assert comparison(finding, for_dashboards("en")) == ""


def find_nothing() -> Finding:
    """Return a finding without any content."""
    return Finding("unknown_key", Group.ERROR, Certainty.CERTAIN, Effort.NONE, [])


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
    """Test the comparison and the code without a project."""
    source = with_problems()
    await save_dashboard(client, SOURCE, source)
    entry = await setup_entry(hass)
    assistant = Assistant(hass, entry)
    await assistant.start({"source": SOURCE, "goal": "check"}, "details")
    assert "*Suggestion:*" in assistant.texts["details"]
    await assistant.submit("result", "solve")
    await assistant.submit({"finding": label(assistant, "colour")})
    assert assistant.result["step_id"] == "solution"
    assert assistant.options("action") == ["back", "accept"]
    assert "Show code editor" in assistant.texts["code"]
    assert "| Card | `colour: red` | – |" in assistant.texts["comparison"]
    keys = {str(key): key for key in assistant.result["data_schema"].schema}
    code = keys["code"].description["suggested_value"]
    assert code["entity"] == "light.living_room"
    assert "colour" not in code
    await assistant.submit({"code": code, "action": "back"})
    assert assistant.result["step_id"] == "result"

    await assistant.submit("solve")
    await assistant.submit({"finding": label(assistant, "colour")})
    await assistant.submit({"action": "accept"})
    await assistant.submit("solve")
    assert "colour" not in str(assistant.options("finding"))
    # A card which has to be deleted has no code.
    await assistant.submit({"finding": label(assistant, "light.gone")})
    assert "Delete this card" in assistant.texts["code"]
    assert "code" not in assistant.result["data_schema"].schema
    assert not entry.subentries
    # The original is only read.
    assert await read_dashboard(hass, SOURCE) == source


async def test_several_steps_in_the_dialog(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test a finding with more than one card."""
    source = with_problems()
    cards = source["views"][0]["sections"][0]["cards"]
    cards.append({"type": "tile", "entity": "switch.pump", "colour": "blue"})
    await save_dashboard(client, SOURCE, source)
    assistant = Assistant(hass, await setup_entry(hass))
    await assistant.start({"source": SOURCE, "goal": "check"}, "solve")
    await assistant.submit({"finding": label(assistant, "colour")})
    for number in ("1 / 2", "2 / 2", "1 / 2"):
        assert assistant.texts["code"].startswith(number)
        await assistant.submit({"action": "next"})


async def test_code_in_the_report(
    hass: HomeAssistant, client: MockHAClientWebSocket
) -> None:
    """Test that the code is folded, and that its templates stay as they are."""
    source = with_problems()
    cards = source["views"][0]["sections"][0]["cards"]
    cards.append({"type": "markdown", "content": "{{ now() }}", "colour": "{{ 1 }}"})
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
    shown = Template(found, hass).async_render(parse_result=False)
    assert "{{ now() }}" in shown
    assert "| Card | `colour: {{ 1 }}` | – |" in shown
