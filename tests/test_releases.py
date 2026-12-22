"""Test the script which looks for new releases."""

from copy import deepcopy
import importlib.util
from pathlib import Path
from typing import Any

import pytest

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


def test_nothing_new() -> None:
    """Test that there is no pull request without a reason."""
    contents = SCRIPT.load()
    before = deepcopy(contents)
    assert SCRIPT.check(contents, github(), "2027-01-05") == ""
    assert contents == before


def test_new_releases() -> None:
    """Test the text, and what changes in the files."""
    contents = SCRIPT.load()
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
    assert "/compare/2026.12.3...2027.1.0" in text
    assert "Mushroom" not in text
    assert "`custom:mini-graph-card`" in text
    assert "- `custom:auto-entities`: [2.9.1 > 3.0.0](https://" in text
    assert "- [ ] " in text

    assert contents["bubble"]["checked"] == {"version": "3.10.0", "date": "2027-01-05"}
    cards = contents["cards"]["cards"]
    assert cards["custom:mini-graph-card"]["archived"] is True
    assert cards["custom:auto-entities"]["checked"] == "3.0.0"
    # Everything else stays as it is.
    for name in SCRIPT.FAMILIES:
        contents[name]["checked"] = before[name]["checked"]
    del cards["custom:mini-graph-card"]["archived"]
    cards["custom:auto-entities"]["checked"] = "2.9.1"
    assert contents == before


def test_missing_projects() -> None:
    """Test a card which was deleted."""
    contents = SCRIPT.load()
    text = SCRIPT.check(contents, lambda path: None, "2027-01-05")
    assert "| Mushroom | 5.5.0 | not found |" in text
    assert "https://github.com/kalkih/mini-graph-card was not found" in text


@pytest.mark.parametrize("name", [*SCRIPT.FAMILIES, "cards"])
def test_format(name: str) -> None:
    """Test that writing a file only changes what is new."""
    text = (SCRIPT.FOLDER / f"{name}.json").read_text(encoding="utf-8")
    assert SCRIPT.dumped(SCRIPT.load()[name]) == text
