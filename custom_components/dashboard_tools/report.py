"""Describe findings and the result of a conversion as Markdown."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from .const import Group
from .convert import Result
from .decisions import Decision, Place
from .findings import Finding
from .texts import Texts

_MANY_PLACES = 4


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


def _place(place: Place, texts: Texts) -> str:
    """Return the view and the card."""
    card = place.card.removeprefix("custom:")
    if place.card == "view":
        return place.view
    name = texts.name(place.title)
    title = f' "{name}"' if name and name != place.card else ""
    return f"{place.view} > {card}{title}"


def finding_text(finding: Finding, texts: Texts, *, short: bool = False) -> str:
    """Return a finding with its place, its reason, and the suggestion."""

    def text(part: str) -> str | None:
        return texts.find(f"finding_{part}", finding.key, **finding.placeholders)

    title = text("title") or finding.key
    places = places_text(finding.places, texts)
    if short:
        place = f" – {places}" if places else ""
        return f"- **{title}**{place}. {text('reason') or ''}"
    loss = text("loss") or texts.option("report", "no_loss")
    details = [
        f"{texts.option('report', 'effort')}: {texts.option('effort', finding.effort)}",
        f"{texts.option('report', 'certainty')}: "
        f"{texts.option('certainty', finding.certainty)}",
    ]
    if finding.source:
        details.append(f"[{texts.option('report', 'source')}]({finding.source})")
    lines = [
        f"**{title}**",
        f"*{places}*" if places else "",
        text("reason") or "",
        f"**{texts.option('report', 'suggestion')}:** {text('fix') or ''}",
        f"**{texts.option('report', 'loss')}:** {loss}",
        " · ".join(details),
    ]
    return "\n\n".join(line for line in lines if line)


def findings_summary(findings: Sequence[Finding], texts: Texts) -> str:
    """Return the number of findings of each group."""
    counts = Counter(finding.group for finding in findings)
    if not findings:
        return texts.option("report", "nothing_found")
    return table(
        ([texts.option("group", group), str(counts[group])] for group in Group),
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
        names = "\n".join(f"- `{item}`" for item in result.missing_entities)
        notes.append(("missing", f"{intro}\n\n{names}"))
    if result.lost:
        notes.append(("lost", listed(result.lost)))
    if result.changed:
        notes.append(("changed", listed(result.changed)))
    if result.kept:
        kept = "\n".join(
            f"- `{card}`: {count}" for card, count in sorted(result.kept.items())
        )
        intro = texts.option("report", "kept_text")
        notes.append(("kept", f"{intro}\n\n{kept}"))
    return notes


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
