"""Build the views with which the user compares, decides, and reads the report."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .const import (
    ACTION_ACCEPT,
    ACTION_APPLY,
    ACTION_UNDO,
    ATTR_ACCEPTED,
    ATTR_DAYS,
    ATTR_FINDING,
    ATTR_PROJECT,
    DOMAIN,
    SNOOZE_DAYS,
    Group,
)
from .convert import Result
from .decisions import Decision, Option
from .findings import CLEANUP, Finding
from .neutral import as_list, with_entity
from .report import (
    acceptance_text,
    code_text,
    conversion_notes,
    coverage,
    date_text,
    finding_text,
    findings_summary,
    places_text,
    question_reason,
    question_title,
)
from .rules import Config
from .store import Acceptance, AppliedChange
from .texts import Texts

DECISIONS_PATH = "dashboard-tools-decisions"
REPORT_PATH = "dashboard-tools-report"
TOOL_PATHS = (DECISIONS_PATH, REPORT_PATH)

# More real cards do not help to decide.
_MAX_CARDS = 6
# The device is the same for all entities, so its name is not necessary.
_SHORT_NAME = {"type": "entity"}
_GROUP_ICONS = {
    Group.ERROR: "mdi:alert-circle-outline",
    Group.FUTURE: "mdi:calendar-clock",
    Group.LOAD: "mdi:speedometer",
    Group.SIMPLIFY: "mdi:broom",
}


# The preview of these does not show when they are visible later.
_OPTION_NOTES = {
    "in_card": "alerts_in_card",
    "summary": "alerts_summary",
    "page": "alerts_page",
}
# More links would not fit next to each other.
_MAX_LINKS = 3
_RESOURCES = "/config/lovelace/resources"
_INTEGRATION = f"/config/integrations/integration/{DOMAIN}"


@dataclass(frozen=True, slots=True)
class Original:
    """What the links and buttons of the report need."""

    path: str
    # Address of each view
    views: list[str]
    editable: bool
    project: str

    def link(self, view: int) -> str:
        """Return the address of a view, ready to be edited if that is possible."""
        name = self.views[view] if view < len(self.views) else "0"
        return f"/{self.path}/{name}{'?edit=1' if self.editable else ''}"


def _text(content: str, columns: int | str = "full") -> Config:
    """Return a text without a frame."""
    return {
        "type": "markdown",
        "content": content,
        "text_only": True,
        "grid_options": {"columns": columns},
    }


def _heading(text: str, icon: str | None = None, *, small: bool = False) -> Config:
    """Return a heading."""
    card = {"type": "heading", "heading": text}
    if icon:
        card["icon"] = icon
    if small:
        card["heading_style"] = "subtitle"
    return card


def decisions_view(
    decisions: Sequence[Decision],
    texts: Texts,
    entities: Mapping[str, str],
    home: str = "",
) -> Config:
    """Return a view with a section for each question.

    The entities belong to the keys of the decisions, and to "finish". The address of
    the first view is for the time after that.
    """
    if decisions:
        warning = texts.option("board", "warning")
        text = texts.option("board", "intro")
        text = f'<ha-alert alert-type="warning">{warning}</ha-alert>\n\n{text}'
    else:
        text = texts.option("board", "no_decisions")
    intro = [_heading(texts.option("board", "decisions"), "mdi:compare"), _text(text)]
    if finish := entities.get("finish"):
        intro.append(
            {
                "type": "tile",
                "entity": finish,
                "name": _SHORT_NAME,
                "tap_action": {
                    "action": "perform-action",
                    "perform_action": "button.press",
                    "target": {"entity_id": finish},
                    "confirmation": {"text": texts.option("board", "confirm")},
                },
                "icon_tap_action": {"action": "none"},
                "hide_state": True,
                "grid_options": {"columns": "full"},
            }
        )
    sections = [{"type": "grid", "column_span": 2, "cards": intro}]
    for number, decision in enumerate(decisions, 1):
        sections.append(_section(number, decision, texts, entities.get(decision.key)))
    if finish:
        # A browser shows this view until the user leaves it, even if it is removed.
        # Without the button there is nothing to decide any more.
        exists = {"condition": "state", "entity": finish, "attribute": "friendly_name"}
        for section in sections:
            section["visibility"] = [{**exists, "state_not": "unknown"}]
        done = {
            "type": "shortcut",
            "label": texts.option("board", "open"),
            "icon": "mdi:view-dashboard",
            "tap_action": {"action": "navigate", "navigation_path": home},
            "grid_options": {"columns": "full"},
        }
        sections.append(
            {
                "type": "grid",
                "column_span": 2,
                "cards": [_text(texts.option("board", "finished")), done],
                "visibility": [{**exists, "state": "unknown"}],
            }
        )
    return {
        "title": texts.option("board", "decisions"),
        "path": DECISIONS_PATH,
        "icon": "mdi:compare",
        "type": "sections",
        "max_columns": 4,
        "sections": sections,
    }


def _section(
    number: int, decision: Decision, texts: Texts, entity: str | None
) -> Config:
    """Return the section for a question, with the cards of all options."""
    places = places_text(decision.places, texts)
    where = texts.option("board", "places", places=places)
    cards = [
        _heading(f"{number}. {question_title(decision, texts)}"),
        _text(f"{question_reason(decision, texts)}\n\n{where}"),
    ]
    options = list(zip(decision.letters, decision.options, strict=True))
    if decision.kind == CLEANUP:
        # There is nothing to see.
        titles = [_title(letter, option, decision, texts) for letter, option in options]
        cards.append(_text(" · ".join(titles)))
    else:
        cards.extend(
            _option(letter, option, samples, decision, texts)
            for (letter, option), samples in zip(
                options, _samples(decision.options), strict=True
            )
        )
    if entity:
        cards.append(
            {
                "type": "tile",
                "entity": entity,
                "name": _SHORT_NAME,
                "features": [{"type": "select-options", "style": "buttons"}],
                "grid_options": {"columns": "full"},
            }
        )
    return {"type": "grid", "column_span": 2, "cards": cards}


def _samples(options: Sequence[Option]) -> list[list[Config]]:
    """Return the cards of all options, without the conditions they have in common.

    Otherwise, there would be nothing to compare while the card is hidden.
    """
    samples = [
        [card for card in option.cards if card.get("card_type") != "pop-up"]
        for option in options
    ]
    conditions = [_conditions(card) for cards in samples for card in cards]
    shared = [
        condition
        for condition in (conditions[0] if conditions else ())
        if all(condition in others for others in conditions)
    ]
    return [[_without(card, shared) for card in cards] for cards in samples]


def _conditions(card: Config) -> list[Any]:
    """Return when a card is visible."""
    return with_entity(card.get("visibility"), str(card.get("entity") or ""))


def _without(card: Config, conditions: list[Any]) -> Config:
    """Return a card without some of its conditions."""
    result = {key: value for key, value in card.items() if key != "visibility"}
    if left := [item for item in _conditions(card) if item not in conditions]:
        result["visibility"] = left
    return result


def _can_hide(card: Config) -> bool:
    """Return True if there can be nothing at the place of a card."""
    if (
        "visibility" in card
        or card.get("type") == "conditional"
        or card.get("show_empty") is False
    ):
        return True
    inner = card.get("cards")
    return bool(inner) and all(_can_hide(item) for item in as_list(inner))


def _option(
    letter: str,
    option: Option,
    cards: list[Config],
    decision: Decision,
    texts: Texts,
) -> Config:
    """Return an option with its real cards."""
    title = _title(letter, option, decision, texts)
    return {
        "type": "vertical-stack",
        "cards": [
            _heading(title, small=True),
            # The cards come first, so the ones of all options are side by side.
            *cards[:_MAX_CARDS],
            *(_text(note) for note in _notes(option, cards, decision, texts)),
        ],
        # Two columns of the view have 24 parts.
        "grid_options": {"columns": 24 // len(decision.options)},
    }


def _title(letter: str, option: Option, decision: Decision, texts: Texts) -> str:
    """Return the name of an option."""
    title = f"{letter.upper()}: {texts.option('option', option.key)}"
    if letter == decision.default:
        title += f" ({texts.option('board', 'recommended')})"
    return title


def _notes(
    option: Option, cards: list[Config], decision: Decision, texts: Texts
) -> list[str]:
    """Return what the user cannot see in the cards."""
    notes = []
    if not cards and decision.kind == "badges":
        notes.append(texts.option("board", "badges_stay"))
    elif not cards and option.key == "original":
        notes.append(texts.option("board", "no_change"))
    elif not cards:
        key = "whole_view" if decision.kind == "masonry" else "nothing_left"
        notes.append(texts.option("board", key))
    elif len(cards) > _MAX_CARDS:
        count = str(len(cards) - _MAX_CARDS)
        notes.append(texts.option("board", "more_cards", count=count))
    if cards and all(_can_hide(card) for card in cards):
        notes.append(texts.option("board", "can_hide"))
    if key := _OPTION_NOTES.get(option.key):
        notes.append(texts.option("board", key))
    if any(card.get("card_type") == "pop-up" for card in option.cards):
        notes.append(texts.option("board", "popup"))
    if option.views:
        notes.append(texts.option("board", "subview"))
    if option.lost:
        lost = ", ".join(texts.missing(key) for key in option.lost)
        notes.append(texts.option("board", "lost", lost=lost))
    if option.key == "suggestion" and (
        loss := texts.find("finding_loss", decision.kind, **decision.placeholders)
    ):
        notes.append(texts.option("board", "difference", difference=loss))
    return ["\n\n".join(notes)] if notes else []


def report_view(
    findings: Sequence[Finding] | None,
    result: Result,
    texts: Texts,
    *,
    entities: int,
    original: Original,
    accepted: Sequence[tuple[Finding, Acceptance]] = (),
    changes: Sequence[AppliedChange] = (),
    can_undo: bool = False,
    refresh: str | None = None,
) -> Config:
    """Return a view with everything the user should know."""
    sections = []
    if findings is None:
        summary = coverage(result, len(original.views), entities, texts)
    else:
        summary = findings_summary(findings, texts, len(accepted))
        if findings:
            summary += f"\n\n{texts.option('board', 'report_intro')}"
    intro = [
        _heading(texts.option("board", "report"), "mdi:clipboard-text-outline"),
        _text(summary),
    ]
    if refresh:
        press = {
            "action": "perform-action",
            "perform_action": "button.press",
            "target": {"entity_id": refresh},
        }
        intro.append(
            {
                "type": "tile",
                "entity": refresh,
                "name": _SHORT_NAME,
                "tap_action": press,
                "icon_tap_action": {"action": "none"},
                "hide_state": True,
                "grid_options": {"columns": "full"},
            }
        )
    sections.append({"type": "grid", "cards": intro})
    for group in Group:
        items = [item for item in findings or () if item.group is group]
        if items:
            cards = [_heading(texts.option("group", group), _GROUP_ICONS[group])]
            for item in items:
                cards.extend(_finding(item, texts, original))
            sections.append({"type": "grid", "cards": cards})
    if accepted:
        title = texts.option("report", "accepted")
        cards = [_heading(title, "mdi:check-circle-outline")]
        for item, acceptance in accepted:
            cards.append(_text(acceptance_text(item, acceptance, texts)))
            cards.append(_buttons(_note(texts), _reopen(item, texts, original)))
        sections.append({"type": "grid", "cards": cards})
    if changes and findings is not None:
        sections.append(_changes(changes, texts, original, can_undo))
    if findings is None:
        sections.extend(
            {
                "type": "grid",
                "cards": [
                    _heading(texts.option("report", f"{key}_title")),
                    _text(text),
                ],
            }
            for key, text in conversion_notes(result, texts)
        )
    return {
        "title": texts.option("board", "report"),
        "path": REPORT_PATH,
        "icon": "mdi:clipboard-text-outline",
        "type": "sections",
        "max_columns": 4,
        "sections": sections,
    }


def _finding(finding: Finding, texts: Texts, original: Original) -> list[Config]:
    """Return a finding with buttons to correct or to accept it."""
    title = texts.option("finding_title", finding.key, **finding.placeholders)
    return [
        _heading(title.replace("`", ""), small=True),
        _text(
            "\n\n".join(
                filter(None, (finding_text(finding, texts), code_text(finding, texts)))
            )
        ),
        # More buttons would not fit into one row on a phone.
        _buttons(*_links(finding, texts, original), *_apply(finding, texts, original)),
        _buttons(
            _action(
                "mdi:check",
                texts.option("report", "accept"),
                ACTION_ACCEPT,
                {**_ids(finding, original), ATTR_ACCEPTED: True},
            ),
            _action(
                "mdi:clock-outline",
                texts.option("report", "snooze", days=str(SNOOZE_DAYS)),
                ACTION_ACCEPT,
                {**_ids(finding, original), ATTR_DAYS: SNOOZE_DAYS},
            ),
        ),
    ]


def _buttons(*buttons: Config) -> Config:
    """Return a row with small buttons."""
    return {"type": "heading", "badges": list(buttons)}


def _action(
    icon: str, text: str, action: str, data: Config, confirmation: str | None = None
) -> Config:
    """Return a small button for an action of this integration."""
    tap: Config = {
        "action": "perform-action",
        "perform_action": f"{DOMAIN}.{action}",
        "data": data,
    }
    if confirmation:
        tap["confirmation"] = {"text": confirmation}
    return {"type": "button", "icon": icon, "text": text, "tap_action": tap}


def _ids(finding: Finding, original: Original) -> Config:
    """Return how an action finds a finding."""
    return {ATTR_PROJECT: original.project, ATTR_FINDING: finding.fingerprint}


def _apply(finding: Finding, texts: Texts, original: Original) -> list[Config]:
    """Return a button to change the original, if that is possible."""
    if not finding.edits or not original.editable:
        return []
    return [
        _action(
            "mdi:auto-fix",
            texts.option("report", "apply"),
            ACTION_APPLY,
            _ids(finding, original),
            texts.option("report", "apply_confirm"),
        )
    ]


def _reopen(finding: Finding, texts: Texts, original: Original) -> Config:
    """Return a button to show an accepted finding again."""
    return _action(
        "mdi:undo",
        texts.option("report", "reopen"),
        ACTION_ACCEPT,
        {**_ids(finding, original), ATTR_ACCEPTED: False},
    )


def _note(texts: Texts) -> Config:
    """Return a button to the place where notes are written."""
    return {
        "type": "button",
        "icon": "mdi:note-edit-outline",
        "text": texts.option("report", "note"),
        "tap_action": {"action": "navigate", "navigation_path": _INTEGRATION},
    }


def _changes(
    changes: Sequence[AppliedChange], texts: Texts, original: Original, can_undo: bool
) -> Config:
    """Return a list of all changes to the original, the last one comes first."""
    lines = "\n".join(
        f"- {date_text(item.time, texts)}: {item.title}" for item in reversed(changes)
    )
    cards = [_heading(texts.option("report", "applied"), "mdi:auto-fix"), _text(lines)]
    if can_undo:
        undo = _action(
            "mdi:undo",
            texts.option("report", "undo"),
            ACTION_UNDO,
            {ATTR_PROJECT: original.project},
            texts.option("report", "undo_confirm", title=changes[-1].title),
        )
        cards.append(_buttons(undo))
    else:
        cards.append(_text(texts.option("report", "undo_changed")))
    return {"type": "grid", "cards": cards}


def _links(finding: Finding, texts: Texts, original: Original) -> list[Config]:
    """Return buttons which lead to the cards of a finding."""
    word = texts.option("report", "edit" if original.editable else "show")
    if finding.key.startswith("resource_"):
        found = {_RESOURCES: texts.option("report", "resources")}
    else:
        views = {place.index: place.view for place in finding.places}
        single = len(views) == 1
        found = {
            original.link(index): word if single else f"{word}: {view}"
            for index, view in views.items()
        }
    return [
        {
            "type": "button",
            "icon": "mdi:pencil" if original.editable else "mdi:eye",
            "text": text,
            "tap_action": {"action": "navigate", "navigation_path": path},
        }
        for path, text in list(found.items())[:_MAX_LINKS]
    ]


def without_tool_views(config: Config) -> Config:
    """Return a dashboard without the views from above."""
    views = [
        view
        for view in config.get("views", ())
        if not (isinstance(view, dict) and view.get("path") in TOOL_PATHS)
    ]
    return {**config, "views": views}
