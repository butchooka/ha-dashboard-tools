"""Compare the rule files with the latest releases of all cards.

New versions are written into the rule files as "latest". The rules themselves never
change automatically: somebody has to compare the changes of a card with its rule file,
and test them. Only then "checked" gets the new version, because Home Assistant warns
about all versions after this one.

    python scripts/check_releases.py

The name of a file is optional. It gets the text for a pull request, if there is
something new.
"""

import base64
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
# The native cards are not in the repository of Home Assistant itself.
FRONTEND = "home-assistant/frontend"
FRONTEND_VERSION = "homeassistant/components/frontend/manifest.json"

# Returns the answer of the GitHub API for a path, or None if there is nothing.
type Get = Callable[[str], Mapping[str, Any] | None]

_CHECKLIST = """\
Before merging:

- [ ] Compare the changes with the rule file: new, renamed, and removed keys
- [ ] Raise `versions.below` if the new version is not covered yet
- [ ] Raise `checked` when the rules fit, and delete `latest`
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


def write_latest(rules: dict[str, Any], latest: Any) -> None:
    """Write the latest version directly below the checked one."""
    content = {key: value for key, value in rules.items() if key != "latest"}
    rules.clear()
    for key, value in content.items():
        rules[key] = value
        if key == "checked":
            rules["latest"] = latest


def changes(rules: Mapping[str, Any], get: Get, tag: str) -> str:
    """Return the link to everything that has changed since the last check."""
    repository = rules["repository"]
    old = rules["checked"]["version"]
    if rules["family"] == "native":
        manifest = get(f"repos/{repository}/contents/{FRONTEND_VERSION}?ref={tag}")
        text = base64.b64decode(manifest["content"]).decode() if manifest else ""
        before = re.search(rf"{FRONTEND}/blob/([\d.]+)/", rules["source"])
        after = re.search(r"home-assistant-frontend==([\d.]+)", text)
        if before and after:
            return f"{GITHUB}/{FRONTEND}/compare/{before[1]}...{after[1]}"
    prefix = "v" if tag.startswith("v") else ""
    return f"{GITHUB}/{repository}/compare/{prefix}{old}...{tag}"


def check_family(rules: dict[str, Any], get: Get, today: str) -> str | None:
    """Note the latest version of a family. Return a row of a table if it is new."""
    repository = rules["repository"]
    release = get(f"repos/{repository}/releases/latest")
    if release is None:
        return f"| {rules['name']} | {rules['checked']['version']} | not found | |"
    tag = str(release["tag_name"])
    old = rules["checked"]["version"]
    known = rules.get("latest", rules["checked"])["version"]
    if numbers(tag) <= max(numbers(known), numbers(old)):
        return None
    new = tag.removeprefix("v")
    write_latest(rules, {"version": new, "date": today})
    covered = numbers(new) < numbers(rules["versions"]["below"])
    links = [
        f"[changes]({changes(rules, get, tag)})",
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
            known = rule.get("latest", old)
            if numbers(new) > max(numbers(known), numbers(old)):
                write_latest(rule, new)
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
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
