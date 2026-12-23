"""Apply the suggestions of a check to a copy of the dashboard."""

from collections.abc import Mapping, Sequence

from .convert import Result
from .decisions import Decisions, Option, places_of
from .findings import CLEANUP, Change, Finding, apply
from .rules import Config
from .snapshot import Snapshot
from .walk import Path, entity_ids, relink

# A matter of taste, so nothing changes without being asked for.
_KEEP = {"masonry"}


def optimize(
    source: Config,
    findings: Sequence[Finding],
    snapshot: Snapshot,
    choices: Mapping[str, str],
    *,
    source_path: str = "",
    target_path: str = "",
) -> Result:
    """Return the dashboard with all chosen suggestions."""
    decisions = Decisions(choices)
    result = Result()
    groups: dict[str, list[Finding]] = {}
    for finding in findings:
        if finding.decision and finding.edits:
            groups.setdefault(finding.decision, []).append(finding)

    chosen: list[tuple[Path, Change]] = []
    # Small corrections first, so they are also part of the other suggestions.
    for key, items in sorted(groups.items(), key=lambda group: group[0] != CLEANUP):
        first = items[0]
        kind = CLEANUP if key == CLEANUP else first.key
        count = sum(len(item.edits) for item in items)
        options = [
            Option("original", first.before),
            Option("suggestion", first.after),
        ]
        places = [place for item in items for place in item.places]
        placeholders = {**first.placeholders, "count": str(count)}
        if key != CLEANUP:
            placeholders = first.placeholders
        option = None
        for place in places:
            option = decisions.choose(
                key,
                kind,
                options,
                place,
                recommended=int(first.key not in _KEEP),
                **placeholders,
            )
        if option is not None and option.key == "suggestion":
            chosen.extend(edit for item in items for edit in item.edits)

    result.config = relink(apply(source, chosen), source_path, target_path)
    result.decisions = list(decisions.items.values())
    known = frozenset(snapshot.entities)
    missing = (entity_ids(source, known) & known) - entity_ids(result.config, known)
    result.missing_entities = places_of(source, sorted(missing))
    return result
