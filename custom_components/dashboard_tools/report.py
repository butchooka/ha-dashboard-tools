"""Describe findings and the result of a conversion as Markdown."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
import json
from typing import Any

import yaml

from homeassistant.util import dt as dt_util

from .const import Group
from .convert import Result
from .decisions import Decision, Place
from .findings import Finding, Snippet
from .store import Acceptance
from .texts import Texts

_MANY_PLACES = 4
# More code would make the report hard to read.
_MANY_SNIPPETS = 3
_LONG_CODE = 5000
_MANY_ROWS = 8
_CARD_KEYS = ("cards", "elements", "entities")


def table(rows: Iterable[Sequence[str]], header: Sequence[str]) -> str:
    """Return a table. The first column is text, all others are numbers."""
    lines = [
        f"| {' | '.join(header)} |",
        f"|---|{'---:|' * (len(header) - 1)}",
    ]
    lines.extend(
        f"| {' | '.join(cell.replace('|', '/') for cell in row)} |" for row in rows
    )
    return "\n".join(lines)


def places_text(places: Sequence[Place], texts: Texts) -> str:
    """Return where something is, as short as possible."""
    if not places:
        return ""
    names = list(dict.fromkeys(_place(place, texts) for place in places))
    if len(names) <= _MANY_PLACES:
        return ", ".join(names)
    views = Counter(place.view for place in places)
    return ", ".join(
        f"{view} ({count})" if count > 1 else view for view, count in views.items()
    )


def comparison(finding: Finding, texts: Texts) -> str:
    """Return a table with now and later side by side, empty without a suggestion."""
    if not finding.rows:
        return ""

    def cell(text: str | None) -> str:
        if text is None:
            return "–"
        # A line in a table ends at each bar, also inside of code.
        return f"`{text.replace('`', "'").replace('|', '\\|')}`"

    header = [texts.option("report", key) for key in ("where", "now", "later")]
    lines = [f"| {' | '.join(header)} |", "|---|---|---|"]
    for row in finding.rows[:_MANY_ROWS]:
        where = row.where or texts.option("report", "card")
        if row.count > 1:
            where += f" ({row.count} ×)"  # noqa: RUF001
        lines.append(f"| {where} | {cell(row.old)} | {cell(row.new)} |")
    text = "\n".join(lines)
    if (more := len(finding.rows) - _MANY_ROWS) > 0:
        text += f"\n\n{texts.option('report', 'more_rows', count=str(more))}"
    return text


def raw(text: str) -> str:
    """Return a text for a dashboard whose templates are not calculated."""
    if "{{" not in text and "{%" not in text and "{#" not in text:
        return text
    # Nothing else can end the block.
    return f"{{% raw %}}{text.replace('endraw', 'end raw')}{{% endraw %}}"


def _place(place: Place, texts: Texts) -> str:
    """Return the view and the card."""
    card = place.card.removeprefix("custom:")
    if place.card == "view":
        return place.view
    name = texts.name(place.title)
    title = f' "{name}"' if name and name != place.card else ""
    return f"{place.view} > {card}{title}"


def position(place: Place, texts: Texts) -> str:
    """Return where to look for a card in its view, or an empty text."""
    parts = []
    section = numbers = None
    path = place.path
    for key, number in pairwise(path[2:]):
        if not isinstance(number, int):
            continue
        if key == "sections":
            section = number + 1
        elif key == "badges":
            return texts.option("report", "place_badge", number=str(number + 1))
        elif key in _CARD_KEYS:
            numbers = f"{numbers}.{number + 1}" if numbers else str(number + 1)
    if section:
        parts.append(texts.option("report", "place_section", number=str(section)))
    if numbers:
        parts.append(texts.option("report", "place_card", number=numbers))
    return ", ".join(parts)


def exact_places(places: Sequence[Place], texts: Texts) -> str:
    """Return a list with every single card."""
    lines = []
    for place in places:
        where = position(place, texts)
        lines.append(f"- {_place(place, texts)}" + (f" ({where})" if where else ""))
    return "\n".join(dict.fromkeys(lines))


def finding_label(finding: Finding, texts: Texts) -> str:
    """Return a finding in one line without any format, for a list to choose from."""
    title = texts.option("finding_title", finding.key, **finding.placeholders)
    places = places_text(finding.places, texts)
    text = f"{texts.option('group', finding.group)}: {title}"
    return (f"{text} – {places}" if places else text).replace("`", "")


def date_text(time: str, texts: Texts) -> str:
    """Return the local date of a time, as it is usual in the language."""
    if (moment := dt_util.parse_datetime(time)) is None:
        return time
    return dt_util.as_local(moment).strftime(texts.option("report", "date_format"))


def acceptance_text(finding: Finding, acceptance: Acceptance, texts: Texts) -> str:
    """Return an accepted finding with its note, and until when it is hidden."""
    parts = [finding_label(finding, texts)]
    if acceptance.until:
        date = date_text(acceptance.until, texts)
        parts.append(f"*{texts.option('report', 'snoozed_until', date=date)}*")
    if acceptance.note:
        # Quoted line by line, so a list in the note cannot mix with the rest.
        parts.append("\n".join(f"> {line}" for line in acceptance.note.splitlines()))
    return "\n\n".join(parts)


def finding_text(finding: Finding, texts: Texts, *, short: bool = False) -> str:
    """Return a finding with its place, its reason, and the suggestion."""

    def text(part: str) -> str | None:
        return texts.find(f"finding_{part}", finding.key, **finding.placeholders)

    title = text("title") or finding.key
    places = places_text(finding.places, texts)
    if short:
        place = f" – {places}" if places else ""
        suggestion = f"*{texts.option('report', 'suggestion')}:* {text('fix') or ''}"
        return f"- **{title}**{place}. {text('reason') or ''} {suggestion}"
    loss = text("loss")
    details = [
        f"{texts.option('report', 'effort')}: {texts.option('effort', finding.effort)}",
        f"{texts.option('report', 'certainty')}: "
        f"{texts.option('certainty', finding.certainty)}",
    ]
    if finding.source:
        details.append(f"[{texts.option('report', 'source')}]({finding.source})")
    many = len(finding.places) > _MANY_PLACES
    lines = [
        # The title is the heading above.
        f"*{places}*" if many else exact_places(finding.places, texts),
        text("reason") or "",
        f"**{texts.option('report', 'suggestion')}:** {text('fix') or ''}",
        _advice(finding, texts),
        f"**{texts.option('report', 'loss')}:** {loss}" if loss else "",
        " · ".join(details),
    ]
    return "\n\n".join(line for line in lines if line)


def _advice(finding: Finding, texts: Texts) -> str:
    """Return what else is known about a finding, as a list."""
    return "\n".join(
        f"- {texts.option('advice', item.key, **item.placeholders)}"
        for item in finding.advice
    )


class _Dumper(yaml.SafeDumper):
    """Write long texts line by line, as the editor of Home Assistant does."""


def _text_node(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    """Return a text, in several lines if it has some."""
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _text_node)


def to_yaml(code: Any) -> str:
    """Return code as YAML."""
    # Dashboards from files contain special types.
    plain = json.loads(json.dumps(code))
    return yaml.dump(
        plain, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=1000
    )


def snippet_text(snippet: Snippet, texts: Texts) -> str:
    """Return where some code belongs, and what to do with it."""
    where = _place(snippet.place, texts)
    if exact := position(snippet.place, texts):
        where += f" ({exact})"
    return f"**{where}:** {texts.option('snippet', snippet.kind)}"


def code_text(finding: Finding, texts: Texts) -> str:
    """Return the code for a finding, folded so the report stays short."""
    if not finding.snippets:
        return ""
    parts = []
    for snippet in finding.snippets:
        parts.append(snippet_text(snippet, texts))
        if snippet.code is not None:
            parts.append(f"````yaml\n{to_yaml(snippet.code)}````")
    code = "\n\n".join(parts)
    if (
        len(finding.snippets) > _MANY_SNIPPETS
        or len(code) > _LONG_CODE
        or "endraw" in code
    ):
        return texts.option("report", "code_in_dialog")
    title = texts.option("report", "code")
    # Templates in the code must not be calculated here.
    return (
        f"<details><summary>{title}</summary>\n\n"
        f"{{% raw %}}{code}{{% endraw %}}\n\n</details>"
    )


def findings_summary(
    findings: Sequence[Finding], texts: Texts, accepted: int = 0
) -> str:
    """Return the number of findings of each group."""
    counts = Counter(finding.group for finding in findings)
    if not findings and not accepted:
        return texts.option("report", "nothing_found")
    rows = [[texts.option("group", group), str(counts[group])] for group in Group]
    if accepted:
        rows.append([texts.option("report", "accepted"), str(accepted)])
    return table(
        rows,
        [texts.option("report", "findings"), texts.option("report", "count")],
    )


def findings_list(findings: Sequence[Finding], texts: Texts) -> str:
    """Return all findings in a short form."""
    parts = []
    for group in Group:
        items = [finding for finding in findings if finding.group is group]
        if items:
            lines = [finding_text(finding, texts, short=True) for finding in items]
            parts.append(f"**{texts.option('group', group)}**\n\n" + "\n".join(lines))
    return "\n\n".join(parts)


def coverage(result: Result, views: int, entities: int, texts: Texts) -> str:
    """Return how much of a dashboard was converted."""
    rows = [
        [texts.option("report", "views"), str(views)],
        [texts.option("report", "converted"), str(result.converted)],
        [texts.option("report", "kept"), str(sum(result.kept.values()))],
        [
            texts.option("report", "entities"),
            f"{entities - len(result.missing_entities)} / {entities}",
        ],
        [texts.option("report", "lost_title"), str(len(result.lost))],
    ]
    return table(rows, ["", texts.option("report", "count")])


def conversion_notes(result: Result, texts: Texts) -> list[tuple[str, str]]:
    """Return everything that is different, as pairs of a heading and a text."""

    def listed(notes: Mapping[str, list[Place]]) -> str:
        return "\n".join(
            f"- {texts.missing(key)}: {places_text(places, texts)}"
            for key, places in sorted(notes.items())
        )

    notes = []
    if result.unknown:
        intro = texts.option("report", "unknown_text")
        notes.append(("unknown", f"{intro}\n\n{listed(result.unknown)}"))
    if result.missing_entities:
        intro = texts.option("report", "missing_text")
        names = "\n".join(
            f"- {texts.name(entity)} (`{entity}`)"
            + (f" – {places_text(places, texts)}" if places else "")
            for entity, places in result.missing_entities.items()
        )
        notes.append(("missing", f"{intro}\n\n{names}"))
    if result.lost:
        notes.append(("lost", _losses(result.lost, texts)))
    if result.changed:
        notes.append(("changed", listed(result.changed)))
    if result.kept:
        kept = "\n".join(
            f"- `{card}`: {count}" for card, count in sorted(result.kept.items())
        )
        intro = texts.option("report", "kept_text")
        notes.append(("kept", f"{intro}\n\n{kept}"))
    return notes


def _losses(lost: Mapping[str, list[Place]], texts: Texts) -> str:
    """Return for each loss all cards which had it, and what helps instead."""
    parts = []
    for key, places in sorted(lost.items()):
        name = texts.missing(key)
        help_key = "feature" if key.startswith("feature:") else key
        advice = texts.find("alternative", help_key) or texts.option(
            "alternative", "other"
        )
        label = texts.option("report", "alternative")
        parts.append(
            f"**{name[:1].upper()}{name[1:]}** ({len(places)})\n\n"
            f"{exact_places(places, texts)}\n\n*{label}:* {advice}"
        )
    return "\n\n".join(parts)


def question_title(decision: Decision, texts: Texts) -> str:
    """Return the title of a decision, also for the name of its entity."""
    placeholders = _placeholders(decision, texts)
    title = (
        texts.find("question", decision.kind, **placeholders)
        or texts.find("finding_title", decision.kind, **placeholders)
        or decision.kind
    )
    return title.replace("`", "")


def question_reason(decision: Decision, texts: Texts) -> str:
    """Return why something has to be decided."""
    placeholders = _placeholders(decision, texts)
    return (
        texts.find("question_reason", decision.kind, **placeholders)
        or texts.find("finding_reason", decision.kind, **placeholders)
        or ""
    )


def _placeholders(decision: Decision, texts: Texts) -> dict[str, str]:
    """Return the values for the texts of a decision."""
    result = dict(decision.placeholders)
    if "missing" in result:
        result["missing"] = texts.missing(result["missing"])
    return result
