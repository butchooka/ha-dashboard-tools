"""Test that both languages are complete."""

import json
from pathlib import Path
import re
from typing import Any

import pytest

from custom_components.dashboard_tools.board import (
    Original,
    decisions_view,
    report_view,
)
from custom_components.dashboard_tools.checks import Checker
from custom_components.dashboard_tools.const import (
    DOMAIN,
    Certainty,
    Effort,
    Goal,
    Group,
    Letter,
    Status,
)
from custom_components.dashboard_tools.convert import Converter
from custom_components.dashboard_tools.neutral import ACTIONS, LOOKS
from custom_components.dashboard_tools.optimize import optimize
from custom_components.dashboard_tools.report import (
    findings_list,
    question_reason,
    question_title,
)
from custom_components.dashboard_tools.rules import Config
from custom_components.dashboard_tools.store import Acceptance, AppliedChange
from custom_components.dashboard_tools.texts import Texts

from .builders import (
    PROBLEM_TEMPLATES,
    RULES,
    clean_dashboard,
    clean_home,
    problem_dashboard,
    problem_home,
    snapshot,
)
from .common import HOME as SMALL_HOME

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "custom_components" / "dashboard_tools"
CODE = "".join(
    path.read_text(encoding="utf-8").replace("'", '"') for path in FOLDER.glob("*.py")
)
LANGUAGES = ("de", "en")


def load(language: str) -> dict[str, Any]:
    """Return the texts of a language."""
    path = FOLDER / "translations" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def texts(content: Any, path: str = "") -> dict[str, str]:
    """Return all texts with their paths."""
    if not isinstance(content, dict):
        return {path: content}
    return {
        found: text
        for key, value in content.items()
        for found, text in texts(value, f"{path}.{key}").items()
    }


def for_dashboards(language: str) -> Texts:
    """Return the texts in the form which the integration uses."""
    selectors = texts(load(language)["selector"], f"component.{DOMAIN}.selector")
    return Texts(selectors)


def options(selector: str) -> set[str]:
    """Return the keys of a list of texts."""
    return set(load("en")["selector"][selector]["options"])


def test_same_keys_and_placeholders() -> None:
    """Test that no language misses a text or a placeholder."""
    english, german = texts(load("en")), texts(load("de"))
    assert english.keys() == german.keys()
    for key, text in english.items():
        for pattern in (r"\{\w+\}", r"\[\w+\](?!\()"):
            assert set(re.findall(pattern, text)) == set(
                re.findall(pattern, german[key])
            ), key


@pytest.mark.parametrize(
    ("selector", "wanted"),
    [
        ("goal", Goal),
        ("goal_short", Goal),
        ("group", Group),
        ("certainty", Certainty),
        ("effort", Effort),
        ("finding_state", Status),
    ],
)
def test_every_option_has_a_text(selector: str, wanted: Any) -> None:
    """Test the options of all lists."""
    assert options(selector) == set(wanted)


def test_every_finding_has_its_texts() -> None:
    """Test the findings which the code can create, and that there are no others."""
    code = (FOLDER / "checks.py").read_text(encoding="utf-8")
    lists = (FOLDER / "lists.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'(?:Finding\(|_cleanup\(|_resource\()\s*"(\w+)"', code))
    kinds = re.findall(r'return "(\w+)"(?:, \[| if )', lists)
    kinds += re.findall(r'else "(\w+)", cards', lists)
    assert len(kinds) == 5
    keys |= {f"filter_fixed_{kind}" for kind in kinds}
    keys |= {item["key"] for item in RULES.families["native"].announcements}
    quoted = set(re.findall(r'"(\w+)"', code))
    known = options("finding_title")
    assert keys <= known
    # Some keys depend on a condition.
    assert known - keys <= quoted
    assert options("finding_reason") == options("finding_fix") == known
    assert options("finding_loss") < known


def test_texts_in_the_code_exist() -> None:
    """Test the texts of the new dashboard."""
    for selector in ("board", "report"):
        asked = set(re.findall(rf'option\(\s*"{selector}", "(\w+)"', CODE))
        assert len(asked) > 5
        assert asked <= options(selector)
        assert options(selector) <= set(re.findall(r'"(\w+)"', CODE)) | {
            f"{key}_{part}"
            for key in ("unknown", "missing", "lost", "changed", "kept")
            for part in ("title", "text")
        }
    names = set(re.findall(r'Option\(\s*"(\w+)"', CODE)) - {"new"}
    assert names == options("option")
    kinds = set(re.findall(r'choose\(\s*f?"[\w{}().]+",\s*"(\w+)"', CODE))
    assert kinds | {"cleanup"} == options("question") == options("question_reason")
    advice = options("alternative")
    assert {"feature", "other"} < advice
    assert advice - {"feature", "other"} <= options("missing")
    # Everything that can be missing after a conversion
    assert LOOKS | set(ACTIONS) <= options("missing")


def test_every_message_exists() -> None:
    """Test errors, reasons, and steps of the dialogs."""
    content = load("en")
    quoted = set(re.findall(r'"(\w+)"', CODE))
    assert set(content["exceptions"]) <= quoted
    assert set(content["issues"]) <= quoted
    services = (FOLDER / "services.yaml").read_text(encoding="utf-8")
    assert set(content["services"]) == set(re.findall(r"^(\w+):", services, re.M))
    dialog = content["config_subentries"]["project"]
    assert set(re.findall(r'reason="(\w+)"', CODE)) == set(dialog["abort"])
    steps = set(re.findall(r"async def async_step_(\w+)", CODE))
    assert set(dialog["step"]) <= steps
    for name, step in dialog["step"].items():
        choices = set(step.get("menu_options", {}))
        assert choices <= steps, name
        assert set(step.get("menu_option_descriptions", {})) <= choices, name
    icons = json.loads((FOLDER / "icons.json").read_text(encoding="utf-8"))["entity"]
    for platform, entities in content["entity"].items():
        assert set(entities) == set(icons[platform]), platform
    assert set(content["entity"]["select"]["decision"]["state"]) == set(Letter)


# Everything at once


def strings(content: Any) -> str:
    """Return all texts of a part of a dashboard."""
    if isinstance(content, dict):
        return "\n".join(
            strings(value)
            for key, value in content.items()
            if key
            in ("badges", "cards", "content", "heading", "sections", "text", "title")
        )
    if isinstance(content, list):
        return "\n".join(map(strings, content))
    return str(content)


@pytest.mark.parametrize("language", LANGUAGES)
def test_check_without_gaps(language: str) -> None:
    """Test that no placeholder is left in the texts for a check."""
    source, home = problem_dashboard(), problem_home()
    words = for_dashboards(language)
    findings = Checker(source, home, RULES, PROBLEM_TEMPLATES).run()
    result = optimize(source, findings, home, {})
    decisions = decisions_view(result.decisions, words, {})
    accepted, findings = findings[:3], findings[3:]
    original = Original("home", ["0"] * 8, True, "project")
    report = report_view(
        findings,
        result,
        words,
        entities=100,
        original=original,
        accepted=[
            (item, Acceptance("Because", "2026-12-24T00:00:00+00:00"))
            for item in accepted
        ],
        changes=[AppliedChange("Test", "2026-12-24T00:00:00+00:00", [])],
        can_undo=True,
        refresh="button.refresh",
    )
    own = "\n".join(
        [
            findings_list(findings, words),
            strings(report),
            *(question_title(item, words) for item in result.decisions),
            *(question_reason(item, words) for item in result.decisions),
        ]
    )
    names = {key for finding in findings for key in finding.placeholders}
    names |= {"places", "lost", "count", "difference", "date", "days"}
    for name in names:
        assert f"[{name}]" not in own + strings(decisions), name
    # Keys would be written with an underscore.
    keys = options("finding_title") | options("question") | options("option")
    for key in keys:
        if "_" in key:
            assert key not in own, key


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("family", ["mushroom", "bubble", "native"])
def test_conversion_without_gaps(language: str, family: str) -> None:
    """Test the texts for a conversion."""
    words = for_dashboards(language)
    for source in (SMALL_HOME, clean_dashboard(), problem_dashboard()):
        _convert(source, family, words)


def _convert(source: Config, family: str, words: Texts) -> None:
    home = clean_home()
    home = snapshot(home.entities.values(), source, areas=home.areas)
    result = Converter(RULES, family, home, {}).run(source)
    answers = {item.key: "a" for item in result.decisions}
    for choices in ({}, answers):
        result = Converter(RULES, family, home, choices).run(source)
        view = decisions_view(result.decisions, words, {})
        original = Original("home", ["home"], False, "project")
        report = report_view(None, result, words, entities=10, original=original)
        text = strings(view) + strings(report)
        for name in ("missing", "card", "count", "lost", "places", "number"):
            assert f"[{name}]" not in text
        for item in result.decisions:
            assert item.kind not in question_title(item, words).split()
            for option in item.options:
                assert option.key in options("option")
                for lost in option.lost:
                    assert lost in options("missing") or lost.startswith("feature:")
