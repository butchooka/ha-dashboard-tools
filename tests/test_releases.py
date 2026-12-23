"""Test the script which looks for new releases."""

import base64
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
from typing import Any

import pytest

from custom_components.dashboard_tools.rules import load_rules

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_releases", ROOT / "scripts" / "check_releases.py"
)
assert SPEC and SPEC.loader
SCRIPT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCRIPT)

LATEST = {
    "home-assistant/core": "2026.12.3",
    "piitaya/lovelace-mushroom": "v5.5.0",
    "Clooos/Bubble-Card": "v3.4.3",
    "Lint-Free-Technology/lovelace-auto-entities": "v2.9.1",
}


def github(archived: tuple[str, ...] = (), **versions: str) -> Any:
    """Return an artificial GitHub."""
    latest = LATEST | {key.replace("__", "/"): tag for key, tag in versions.items()}

    def get(path: str) -> dict[str, Any] | None:
        if "/contents/" in path:
            if not path.endswith("/frontend/manifest.json?ref=2027.1.0"):
                return None
            text = '{"requirements": ["home-assistant-frontend==20270107.1"]}'
            return {"content": base64.encodebytes(text.encode()).decode()}
        repository = path.removeprefix("repos/").removesuffix("/releases/latest")
        if path.endswith("/releases/latest"):
            if (tag := latest.get(repository)) is None:
                return None
            return {
                "tag_name": tag,
                "html_url": f"https://github.com/{repository}/releases/tag/{tag}",
            }
        return {"archived": repository in archived}

    return get


def load() -> dict[str, Any]:
    """Return the rule files as if somebody had just checked these versions."""
    contents = SCRIPT.load()
    for name, version, below in (
        ("native", "2026.12.3", "2027.1"),
        ("mushroom", "5.5.0", "6.0.0"),
        ("bubble", "3.4.3", "4.0.0"),
    ):
        contents[name]["checked"]["version"] = version
        contents[name]["versions"]["below"] = below
        contents[name].pop("latest", None)
    for card in contents["cards"]["cards"].values():
        for key in ("archived", "latest"):
            card.pop(key, None)
    contents["cards"]["cards"]["custom:auto-entities"]["checked"] = "2.9.1"
    frontend = "https://github.com/home-assistant/frontend/blob"
    contents["native"]["source"] = f"{frontend}/20261125.7/src/types.ts"
    return contents


def test_nothing_new() -> None:
    """Test that there is no pull request without a reason."""
    contents = load()
    before = deepcopy(contents)
    assert SCRIPT.check(contents, github(), "2027-01-05") == ""
    assert contents == before


def test_new_releases() -> None:
    """Test the text, and what changes in the files."""
    contents = load()
    before = deepcopy(contents)
    get = github(
        archived=("kalkih/mini-graph-card",),
        **{
            "Clooos__Bubble-Card": "v3.10.0",
            "home-assistant__core": "2027.1.0",
            "Lint-Free-Technology__lovelace-auto-entities": "v3.0.0",
        },
    )
    text = SCRIPT.check(contents, get, "2027-01-05")
    assert "| Home Assistant | 2026.12.3 | 2027.1.0 (not covered yet) |" in text
    assert "| Bubble Card | 3.4.3 | 3.10.0 | " in text
    assert "https://github.com/Clooos/Bubble-Card/compare/v3.4.3...v3.10.0" in text
    # The cards are in another project than the version of Home Assistant.
    assert "home-assistant/frontend/compare/20261125.7...20270107.1" in text
    assert "Mushroom" not in text
    assert "`custom:mini-graph-card`" in text
    assert "- `custom:auto-entities`: [2.9.1 > 3.0.0](https://" in text
    assert "- [ ] " in text

    assert contents["bubble"]["latest"] == {"version": "3.10.0", "date": "2027-01-05"}
    cards = contents["cards"]["cards"]
    assert cards["custom:mini-graph-card"]["archived"] is True
    assert cards["custom:auto-entities"]["latest"] == "3.0.0"

    # The same releases are not new any more, but the next one is.
    noted = deepcopy(contents)
    assert SCRIPT.check(contents, get, "2027-01-12") == ""
    assert contents == noted
    get = github(("kalkih/mini-graph-card",), **{"Clooos__Bubble-Card": "v3.10.1"})
    text = SCRIPT.check(contents, get, "2027-01-19")
    # Nobody has looked at the version in between.
    assert "| Bubble Card | 3.4.3 | 3.10.1 | " in text
    assert "Home Assistant" not in text
    assert contents["bubble"]["latest"]["version"] == "3.10.1"

    # Everything else stays as it is, above all what somebody has checked.
    for name in ("bubble", "native"):
        del contents[name]["latest"]
    del cards["custom:mini-graph-card"]["archived"]
    del cards["custom:auto-entities"]["latest"]
    assert contents == before


def test_unknown_version_of_the_interface() -> None:
    """Test the link if the version of the interface cannot be found."""
    text = SCRIPT.check(
        load(), github(**{"home-assistant__core": "2027.2.0"}), "2027-02-09"
    )
    assert "home-assistant/core/compare/2026.12.3...2027.2.0" in text


def test_rules_with_a_noted_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that the integration still warns about a version nobody has checked."""
    contents = load()
    get = github(
        **{
            "piitaya__lovelace-mushroom": "v7.0.0",
            "Lint-Free-Technology__lovelace-auto-entities": "v3.0.0",
        }
    )
    assert SCRIPT.check(contents, get, "2027-01-05")
    texts = {
        f"{name}.json": SCRIPT.dumped(content) for name, content in contents.items()
    }
    monkeypatch.setattr(Path, "read_text", lambda path, **_: texts[path.name])
    rules = load_rules()
    mushroom = rules.families["mushroom"]
    assert mushroom.checked_version == "5.5.0"
    assert mushroom.fits(mushroom.checked_version)
    assert mushroom.newer("7.0.0")
    assert rules.cards["custom:auto-entities"].checked == "2.9.1"


def test_missing_projects() -> None:
    """Test a card which was deleted."""
    contents = load()
    text = SCRIPT.check(contents, lambda path: None, "2027-01-05")
    assert "| Mushroom | 5.5.0 | not found |" in text
    assert "https://github.com/kalkih/mini-graph-card was not found" in text


@pytest.mark.parametrize("with_text", [False, True])
def test_whole_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, with_text: bool
) -> None:
    """Test the files after a run."""
    before = load()
    for name, content in before.items():
        path = tmp_path / f"{name}.json"
        path.write_text(SCRIPT.dumped(content), encoding="utf-8")
    text = tmp_path / "pull_request.md"
    monkeypatch.setattr(SCRIPT, "FOLDER", tmp_path)
    monkeypatch.setattr(sys, "argv", ["script", *([str(text)] if with_text else [])])
    monkeypatch.setattr(SCRIPT, "get_from_github", github())
    SCRIPT.main()
    assert SCRIPT.load() == before
    assert not text.exists()

    get = github(**{"Clooos__Bubble-Card": "v3.10.0"})
    monkeypatch.setattr(SCRIPT, "get_from_github", get)
    SCRIPT.main()
    after = SCRIPT.load()
    assert after["bubble"].pop("latest")["version"] == "3.10.0"
    assert after == before
    assert text.exists() == with_text


@pytest.mark.parametrize("name", [*SCRIPT.FAMILIES, "cards"])
def test_format(name: str) -> None:
    """Test that writing a file only changes what is new."""
    text = (SCRIPT.FOLDER / f"{name}.json").read_text(encoding="utf-8")
    assert SCRIPT.dumped(SCRIPT.load()[name]) == text
