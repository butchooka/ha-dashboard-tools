"""A dashboard which is created from another one, together with all decisions."""

import asyncio
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EVENT_LOVELACE_UPDATED
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from . import home
from .board import Original, decisions_view, report_view, without_tool_views
from .checks import Checker
from .const import (
    CONF_GOAL,
    CONF_SOURCE,
    CONF_TARGET,
    DOMAIN,
    LOGGER,
    SUBENTRY_PROJECT,
    Goal,
    Letter,
)
from .convert import Converter, Result
from .decisions import Decision
from .findings import Finding, apply, snippets_of
from .optimize import optimize
from .report import finding_label, question_title
from .rules import Config, Rules
from .snapshot import Snapshot
from .store import Acceptance, AppliedChange, ProjectStore, Saved, SavedDecision
from .texts import Texts
from .walk import checksum, entity_ids

# Saving a dashboard several times in a row should cause a single check.
REFRESH_SECONDS = 5
# The default dashboard has no address of its own in the event.
_DEFAULT_PATH = "lovelace"


@dataclass(slots=True)
class Analysis:
    """Everything that is known about a source dashboard."""

    source: Config
    snapshot: Snapshot
    result: Result
    # None if the dashboard is converted
    findings: list[Finding] | None
    # Findings which the user does not want to change
    accepted: list[Finding] = field(default_factory=list)


async def async_analyze(
    hass: HomeAssistant,
    rules: Rules,
    data: Mapping[str, Any],
    saved: Saved,
    accepted: Collection[str] = (),
) -> Analysis:
    """Read a dashboard, and calculate the new one without writing anything."""
    source_path, goal = data[CONF_SOURCE], Goal(data[CONF_GOAL])
    source = await home.async_load(hass, source_path)
    if source is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="source_missing",
            translation_placeholders={"dashboard": source_path},
        )
    snapshot = await home.async_snapshot(hass, saved.changes or None)
    paths = {"source_path": source_path, "target_path": data.get(CONF_TARGET, "")}
    if goal is not Goal.CHECK:
        texts = await Texts.async_create(hass)
        converter = Converter(
            rules,
            goal.value,
            snapshot,
            saved.choices,
            **paths,
            alerts_title=texts.option("board", "alerts"),
        )
        result = await hass.async_add_executor_job(converter.run, source)
        return Analysis(source, snapshot, result, None)
    templates = home.async_read_templates(hass, source)

    def check() -> tuple[list[Finding], Result]:
        findings = Checker(source, snapshot, rules, templates).run()
        # An accepted finding also changes nothing in the new dashboard.
        left = [item for item in findings if item.fingerprint not in accepted]
        _keep_accepted(findings, left)
        for item in findings:
            item.snippets = item.snippets or snippets_of(source, item)
        return findings, optimize(source, left, snapshot, saved.choices, **paths)

    findings, result = await hass.async_add_executor_job(check)
    return Analysis(
        source,
        snapshot,
        result,
        [item for item in findings if item.fingerprint not in accepted],
        [item for item in findings if item.fingerprint in accepted],
    )


def _keep_accepted(findings: list[Finding], left: list[Finding]) -> None:
    """Remove changes of accepted findings from the ones which combine several."""
    kept = {path for item in findings if item not in left for path, _ in item.edits} - {
        path for item in left if item.decision for path, _ in item.edits
    }
    for item in left:
        if item.key == "filter_load":
            item.edits = [edit for edit in item.edits if edit[0] not in kept]


async def async_apply_finding(
    hass: HomeAssistant,
    store: ProjectStore,
    source: str,
    analysis: Analysis,
    fingerprint: str,
) -> None:
    """Apply a suggestion to the original, and remember how it was before."""
    finding = next(
        (
            item
            for item in analysis.findings or ()
            if item.fingerprint == fingerprint and item.edits
        ),
        None,
    )
    if finding is None or not home.is_editable(hass, source):
        raise _error("finding_missing", source)
    new = apply(analysis.source, finding.edits)
    texts = await Texts.async_create(hass)
    if await home.async_load(hass, source) != analysis.source:
        raise _error("original_changed", source)
    await home.async_save(hass, source, new)
    title = finding_label(finding, texts)
    store.remember(source, AppliedChange.between(title, analysis.source, new))
    await store.async_save()


async def async_undo_change(
    hass: HomeAssistant, store: ProjectStore, source: str
) -> None:
    """Take the last change of an original back."""
    changes = store.applied.get(source, [])
    current = await home.async_load(hass, source)
    before = changes[-1].undo(current) if changes and current else None
    if before is None or not home.is_editable(hass, source):
        raise _error("undo_impossible", source)
    await home.async_save(hass, source, before)
    store.applied[source] = changes[:-1]
    await store.async_save()


def _error(key: str, dashboard: str) -> HomeAssistantError:
    """Return an error for the user."""
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={"dashboard": dashboard},
    )


class Project:
    """Keeps the new dashboard up to date with the decisions."""

    def __init__(
        self,
        hass: HomeAssistant,
        runtime: Runtime,
        subentry: ConfigSubentry,
        reload: Callable[[], None],
    ) -> None:
        """Initialize. Another set of decisions needs a reload."""
        self._hass = hass
        self._runtime = runtime
        self._rules = runtime.rules
        self._reload = reload
        self.subentry = subentry
        self.saved = runtime.store.projects.setdefault(self.key, Saved())
        self._lock = asyncio.Lock()
        self._listeners: list[CALLBACK_TYPE] = []
        self._cancel_refresh: CALLBACK_TYPE | None = None
        self._cancel_reminder: CALLBACK_TYPE | None = None

    @property
    def key(self) -> str:
        """Return the key under which the project is stored."""
        return str(self.subentry.unique_id)

    @property
    def goal(self) -> Goal:
        """Return what the project does."""
        return Goal(self.subentry.data[CONF_GOAL])

    @property
    def source(self) -> str:
        """Return the path of the original."""
        return str(self.subentry.data[CONF_SOURCE])

    @property
    def target(self) -> str:
        """Return the path of the new dashboard."""
        return str(self.subentry.data[CONF_TARGET])

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call a function after every change."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Follow the original. Return a function to stop."""

        @callback
        def updated(event: Event) -> None:
            if (event.data.get("url_path") or _DEFAULT_PATH) == self.source:
                self._cancel(refresh=True)
                self._cancel_refresh = async_call_later(
                    self._hass, REFRESH_SECONDS, self._async_refresh
                )

        remove = self._hass.bus.async_listen(EVENT_LOVELACE_UPDATED, updated)
        self._schedule_reminder()

        @callback
        def stop() -> None:
            remove()
            self._cancel(refresh=True, reminder=True)

        return stop

    @callback
    def _cancel(self, *, refresh: bool = False, reminder: bool = False) -> None:
        """Stop waiting."""
        if refresh and self._cancel_refresh:
            self._cancel_refresh()
            self._cancel_refresh = None
        if reminder and self._cancel_reminder:
            self._cancel_reminder()
            self._cancel_reminder = None

    @callback
    def _schedule_reminder(self) -> None:
        """Write the report again as soon as a finding is not hidden any more."""
        self._cancel(reminder=True)
        now = dt_util.utcnow()
        items = self._runtime.store.accepted.get(self.source, {}).values()
        if times := [end for item in items if (end := item.end) and end > now]:
            self._cancel_reminder = async_track_point_in_utc_time(
                self._hass, self._async_refresh, min(times)
            )

    async def _async_refresh(self, now: datetime) -> None:
        """Write the new dashboard again without being asked."""
        if self.saved.pending:
            return
        try:
            await self.async_write()
        except HomeAssistantError as err:
            # Nobody waits for this, and the report stays as it was.
            LOGGER.info("The report was not updated: %s", err)
            self._schedule_reminder()

    def answer(self, decision: SavedDecision) -> str:
        """Return the current answer of a decision."""
        chosen = self.saved.choices.get(decision.key)
        return chosen if chosen in decision.letters else decision.default

    async def async_choose(self, key: str, letter: str) -> None:
        """Change an answer, and write the new dashboard again."""
        previous = dict(self.saved.choices)
        self.saved.choices[key] = Letter(letter).value
        try:
            await self.async_write()
        except HomeAssistantError:
            self.saved.choices = previous
            raise

    async def async_accept(
        self, fingerprint: str, acceptance: Acceptance | None
    ) -> None:
        """Accept a finding or show it again, and write the new dashboard."""
        store = self._runtime.store
        previous = store.accepted.get(self.source, {})
        accepted = {key: item for key, item in previous.items() if key != fingerprint}
        if acceptance:
            accepted[fingerprint] = acceptance
        store.accepted[self.source] = accepted
        try:
            await self.async_write()
        except HomeAssistantError:
            store.accepted[self.source] = previous
            raise

    async def async_apply(self, fingerprint: str) -> None:
        """Apply a suggestion to the original, and remember how it was before."""
        async with self._lock:
            # Without the report, nobody could take the change back.
            await self._async_check_target()
            await async_apply_finding(
                self._hass,
                self._runtime.store,
                self.source,
                await self.async_analyze(),
                fingerprint,
            )
        await self.async_write()

    async def async_undo(self) -> None:
        """Take the last change of the original back."""
        async with self._lock:
            await self._async_check_target()
            await async_undo_change(self._hass, self._runtime.store, self.source)
        await self.async_write()

    async def async_analyze(self) -> Analysis:
        """Read the original."""
        return await async_analyze(
            self._hass,
            self._rules,
            self.subentry.data,
            self.saved,
            self._runtime.store.active(self.source),
        )

    async def _async_check_target(self) -> Config:
        """Return the new dashboard if it is still as it was written."""
        current = await home.async_load(self._hass, self.target)
        if current is None:
            raise self._error("target_missing")
        if not home.is_empty(current) and checksum(current) != self.saved.written:
            raise self._error("target_changed")
        return current

    async def async_write(self, *, force: bool = False) -> None:
        """Create the new dashboard.

        Manual changes are only overwritten if the user has asked for that.
        """
        async with self._lock:
            if force:
                current = await home.async_load(self._hass, self.target)
                if current is None:
                    raise self._error("target_missing")
            else:
                current = await self._async_check_target()
            analysis = await self.async_analyze()
            changed = await self._async_update_decisions(analysis.result.decisions)
            config = await self._async_build(analysis)
            if config != current:
                await home.async_save(self._hass, self.target, config)
            self.saved.written = checksum(config)
            # With other decisions, their entities have to be created before the
            # dashboard can contain them.
            self.saved.pending = changed
            await self._runtime.store.async_save()
        self._schedule_reminder()
        if changed:
            self._reload()
        for listener in list(self._listeners):
            listener()

    async def _async_update_decisions(self, decisions: list[Decision]) -> bool:
        """Remember the decisions. Return True if they are different."""
        texts = await Texts.async_create(self._hass)
        new = saved_decisions(decisions, texts)
        changed = [(item.key, item.letters) for item in new] != [
            (item.key, item.letters) for item in self.saved.decisions
        ]
        self.saved.decisions = new
        return changed

    async def _async_build(self, analysis: Analysis) -> Config:
        """Return the new dashboard together with the views to decide."""
        texts = await Texts.async_create(self._hass)
        result = analysis.result
        known = frozenset(analysis.snapshot.entities)
        entities = self._entities()
        accepted = self._runtime.store.active(self.source)
        changes = self._runtime.store.applied.get(self.source, [])
        config = {**result.config}
        # Links can contain the number of a view, so the new ones are the last ones.
        config["views"] = [
            *config.get("views", ()),
            decisions_view(
                result.decisions,
                texts,
                entities,
                f"/{self.target}/{_first_path(config)}",
            ),
            report_view(
                analysis.findings,
                result,
                texts,
                accepted=[
                    (item, accepted[item.fingerprint])
                    for item in analysis.accepted
                    if item.fingerprint in accepted
                ],
                changes=changes,
                can_undo=bool(changes)
                and changes[-1].undo(analysis.source) is not None,
                original=Original(
                    self.source,
                    [
                        str(view.get("path") or number)
                        for number, view in enumerate(analysis.source.get("views", ()))
                    ],
                    home.is_editable(self._hass, self.source),
                    self.key,
                ),
                refresh=entities.get("refresh"),
                entities=len(entity_ids(analysis.source, known) & known),
            ),
        ]
        return config

    def _entities(self) -> dict[str, str]:
        """Return the entities for the decisions, and the buttons."""
        registry = er.async_get(self._hass)
        wanted = [("button", "finish"), ("button", "refresh")]
        wanted.extend(("select", item.key) for item in self.saved.decisions)
        return {
            key: entity_id
            for platform, key in wanted
            if (
                entity_id := registry.async_get_entity_id(
                    platform, DOMAIN, f"{self.key}_{key}"
                )
            )
        }

    async def async_finish(self) -> None:
        """Remove the views to decide. The new dashboard belongs to the user now."""
        async with self._lock:
            await async_remove_tool_views(self._hass, self.target)

    def _error(self, key: str) -> HomeAssistantError:
        """Return an error for the user."""
        return _error(key, self.target)


def _first_path(config: Config) -> str:
    """Return the address of the first view."""
    views = config.get("views") or [{}]
    return str(views[0].get("path") or 0)


async def async_remove_tool_views(hass: HomeAssistant, path: str) -> None:
    """Remove the decisions and the report from a dashboard if it still exists."""
    if (current := await home.async_load(hass, path)) is None:
        return
    if (config := without_tool_views(current)) != current:
        await home.async_save(hass, path, config)


def saved_decisions(decisions: list[Decision], texts: Texts) -> list[SavedDecision]:
    """Return decisions in a form which can be stored."""
    return [
        SavedDecision(
            item.key,
            [letter.value for letter in item.letters],
            item.default.value,
            question_title(item, texts),
        )
        for item in decisions
    ]


@dataclass(slots=True)
class Runtime:
    """Data of the integration while it is loaded."""

    rules: Rules
    store: ProjectStore
    projects: dict[str, Project] = field(default_factory=dict)


type ToolsConfigEntry = ConfigEntry[Runtime]


def project_subentries(entry: ConfigEntry) -> list[ConfigSubentry]:
    """Return all projects of the entry."""
    return list(entry.get_subentries_of_type(SUBENTRY_PROJECT))
