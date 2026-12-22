"""Compare the rule files with the latest releases of all cards.

New versions are written into the rule files, together with a text for a pull request.
The rules themselves never change automatically: somebody has to compare the changes of
a card with its rule file, and test them, before the pull request is merged.

    python scripts/check_releases.py pull_request.md
"""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import urllib.error
import urllib.request

FOLDER = Path(__file__).parents[1] / "custom_components/dashboard_tools/rules"
FAMILIES = ("native", "mushroom", "bubble")
GITHUB = "https://github.com"

# Returns the answer of the GitHub API for a path, or None if there is nothing.
type Get = Callable[[str], Mapping[str, Any] | None]

_CHECKLIST = """\
Before merging:

- [ ] Compare the changes with the rule file: new, renamed, and removed keys
- [ ] Raise `versions.below` if the new version is not covered yet
- [ ] Convert a dashboard there and back in a test instance
"""


def numbers(version: str) -> list[int]:
    """Return the numbers of a version, to compare it with another one."""
    return [int(part) for part in re.findall(r"\d+", version)]


def dumped(content: Mapping[str, Any]) -> str:
    """Return the content of a rule file. Lists of texts stay on one line."""
    text = json.dumps(content, indent=2, ensure_ascii=False)
    lists = r"\[\s+((?:\"[^\"]*\",?\s*)+)\]"
    return re.sub(lists, lambda found: f"[{' '.join(found[1].split())}]", text) + "\n"


def load() -> dict[str, dict[str, Any]]:
    """Return the content of all rule files."""
    return {
        name: json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
        for name in (*FAMILIES, "cards")
    }


def check_family(rules: dict[str, Any], get: Get, today: str) -> str | None:
    """Update the version of a family. Return a row of a table if there is a new one."""
    repository = rules["repository"]
    release = get(f"repos/{repository}/releases/latest")
    if release is None:
        return f"| {rules['name']} | {rules['checked']['version']} | not found | |"
    tag = str(release["tag_name"])
    old = rules["checked"]["version"]
    if numbers(tag) <= numbers(old):
        return None
    prefix = "v" if tag.startswith("v") else ""
    new = tag.removeprefix("v")
    rules["checked"] = {"version": new, "date": today}
    covered = numbers(new) < numbers(rules["versions"]["below"])
    links = [
        f"[changes]({GITHUB}/{repository}/compare/{prefix}{old}...{tag})",
        f"[release]({release['html_url']})",
        f"[keys]({rules['source']})",
    ]
    note = "" if covered else " (not covered yet)"
    return f"| {rules['name']} | {old} | {new}{note} | {', '.join(links)} |"


def check_cards(rules: dict[str, Any], get: Get) -> list[str]:
    """Update everything about other cards. Return a line for every change."""
    lines = []
    for card, rule in rules["cards"].items():
        if not (repository := rule.get("repository")):
            continue
        if old := rule.get("checked"):
            current = rule.get("successor", rule)["repository"]
            release = get(f"repos/{current}/releases/latest") or {}
            new = str(release.get("tag_name", old)).removeprefix("v")
            if numbers(new) > numbers(old):
                rule["checked"] = new
                lines.append(f"- `{card}`: [{old} > {new}]({release['html_url']})")
        project = get(f"repos/{repository}")
        if project is None:
            lines.append(f"- `{card}`: {GITHUB}/{repository} was not found")
            continue
        archived = bool(project.get("archived"))
        if archived == rule.get("archived", False):
            continue
        rule.pop("archived", None)
        if archived:
            rule["archived"] = True
        state = "is archived now" if archived else "is not archived any more"
        lines.append(f"- `{card}`: {GITHUB}/{repository} {state}")
    return lines


def check(contents: dict[str, dict[str, Any]], get: Get, today: str) -> str:
    """Update all contents. Return the text for the pull request, or nothing."""
    rows = [check_family(contents[name], get, today) for name in FAMILIES]
    rows = [row for row in rows if row]
    lines = check_cards(contents["cards"], get)
    parts = []
    if rows:
        header = "| Cards | Checked | Latest | |\n|---|---|---|---|"
        parts.append("\n".join([header, *rows]))
    if lines:
        parts.append("\n".join(lines))
    return "\n\n".join([*parts, _CHECKLIST]) if parts else ""


def get_from_github(path: str) -> Mapping[str, Any] | None:
    """Ask the GitHub API."""
    request = urllib.request.Request(f"https://api.github.com/{path}")
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise


def main() -> None:
    """Update the rule files, and write the text if there is something new."""
    contents = load()
    today = datetime.now(UTC).date().isoformat()
    text = check(contents, get_from_github, today)
    print(text or "Nothing new")
    if not text:
        return
    for name, content in contents.items():
        (FOLDER / f"{name}.json").write_text(dumped(content), encoding="utf-8")
    Path(sys.argv[1]).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
