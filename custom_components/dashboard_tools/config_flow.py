"""Assistant for projects."""

import asyncio
from collections.abc import Coroutine
import re
from typing import Any, override
from urllib.parse import urlsplit

import probatio

from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    FlowType,
    SubentryFlowContext,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)
from homeassistant.util.ulid import ulid_now

from . import home
from .actions import acceptance
from .board import DECISIONS_PATH, REPORT_PATH
from .const import (
    ATTR_DAYS,
    ATTR_NOTE,
    CONF_ACCEPTED,
    CONF_ACTION,
    CONF_ADDRESS,
    CONF_CODE,
    CONF_FINDING,
    CONF_GOAL,
    CONF_SOURCE,
    CONF_STATE,
    CONF_TARGET,
    DOMAIN,
    LOGGER,
    SNOOZE_DAYS,
    SUBENTRY_PROJECT,
    Goal,
    Status,
    Step,
)
from .findings import Finding
from .project import (
    Analysis,
    Project,
    ToolsConfigEntry,
    async_analyze,
    async_apply_finding,
    async_undo_change,
    project_subentries,
    saved_decisions,
)
from .report import (
    conversion_notes,
    coverage,
    finding_label,
    finding_text,
    findings_list,
    findings_summary,
    places_text,
    question_title,
    snippet_text,
)
from .rules import Family
from .store import Acceptance, Saved
from .texts import Texts
from .walk import entity_ids

# Long enough to see how often sensors change, short enough to wait for it.
MEASURE_SECONDS = 30

_ADDRESS = re.compile(r"[a-z0-9_-]+")


class DashboardToolsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add the list of projects."""

    VERSION = 1
    MINOR_VERSION = 1

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the flow for a project."""
        return {SUBENTRY_PROJECT: ProjectSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain what this does before the first project."""
        if user_input is None:
            return self.async_show_form(
                step_id="user", data_schema=probatio.Schema({}), last_step=False
            )
        texts = await Texts.async_create(self.hass)
        return self.async_create_entry(title=texts.option("board", "title"), data={})

    @override
    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Continue with the first project."""
        flow = await self.hass.config_entries.subentries.async_init(
            (result["result"].entry_id, SUBENTRY_PROJECT),
            context=SubentryFlowContext(source=SOURCE_USER),
        )
        result["next_flow"] = (FlowType.CONFIG_SUBENTRIES_FLOW, flow["flow_id"])
        return result


class ProjectSubentryFlow(ConfigSubentryFlow):
    """Check or convert a dashboard, or change an existing project."""

    def __init__(self) -> None:
        """Initialize."""
        self._data: dict[str, Any] = {}
        self._saved = Saved()
        self._titles: dict[str, str] = {}
        self._texts: dict[str, str] = {}
        self._useful = False
        self._labels: dict[str, str] = {}
        self._finding = ""
        self._analysis: Analysis | None = None
        # Number of the card for which the code is shown
        self._number = 0
        self._searched = False
        self._work: asyncio.Task[Any] | None = None

    # Step 1: which dashboard, and what to do with it

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose the dashboard and the goal."""
        entry: ToolsConfigEntry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        dashboards = [
            item
            for item in await home.async_list(self.hass)
            if not item.empty and item.path not in self._targets()
        ]
        if not dashboards:
            return self.async_abort(reason="no_dashboard")
        self._titles = {item.path: item.title for item in dashboards}
        if user_input is not None:
            self._data = dict(user_input)
            self._saved = Saved()
            family = entry.runtime_data.rules.families.get(user_input[CONF_GOAL])
            if (
                family
                and family.resource
                and not await self._async_is_installed(family)
            ):
                return await self.async_step_card_missing()
            return await self.async_step_analyze()
        schema = probatio.Schema(
            {
                probatio.Required(CONF_SOURCE, default=dashboards[0].path): _options(
                    self._titles
                ),
                probatio.Required(CONF_GOAL, default=Goal.CHECK.value): SelectSelector(
                    SelectSelectorConfig(
                        options=[goal.value for goal in Goal],
                        mode=SelectSelectorMode.LIST,
                        translation_key="goal",
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, self._data),
            last_step=False,
        )

    def _targets(self) -> set[str]:
        """Return the dashboards which other projects write."""
        return {
            subentry.data[CONF_TARGET]
            for subentry in project_subentries(self._get_entry())
        }

    async def _async_is_installed(self, family: Family) -> bool:
        """Return True if the cards of a family are available."""
        snapshot = await home.async_snapshot(self.hass)
        return family.repository.lower() in snapshot.versions or any(
            str(family.resource) in resource.url.lower()
            for resource in snapshot.resources
        )

    async def async_step_card_missing(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show where to get the cards. They are not installed automatically."""
        rules = self._get_entry().runtime_data.rules
        family = rules.families[self._data[CONF_GOAL]]
        owner, _, repository = family.repository.partition("/")
        link = (
            "https://my.home-assistant.io/redirect/marketplace_repository/"
            f"?owner={owner}&repository={repository}&category=plugin"
        )
        return self.async_show_menu(
            step_id="card_missing",
            menu_options=["user"],
            description_placeholders={"name": family.name, "link": link},
        )

    # Step 2: read, measure, and calculate

    async def async_step_analyze(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Look at the dashboard, for a check together with its load."""
        return self._show_work("analyze", "analyzing", self._async_analyze())

    async def _async_analyze(self) -> Analysis:
        """Measure the load, and calculate the new dashboard."""
        if self._data[CONF_GOAL] == Goal.CHECK:
            self._saved.changes = await home.async_measure(
                self.hass, MEASURE_SECONDS, self.async_update_progress
            )
        return await self._async_calculate()

    async def _async_calculate(self, more: dict[str, str] | None = None) -> Analysis:
        """Calculate the new dashboard with everything that is known so far."""
        runtime = self._get_entry().runtime_data
        accepted = runtime.store.active(self._data[CONF_SOURCE])
        return await async_analyze(
            self.hass,
            runtime.rules,
            {**self._data, **(more or {})},
            self._saved,
            accepted,
        )

    def _show_work(
        self, step_id: str, action: str, work: Coroutine[Any, Any, Any]
    ) -> SubentryFlowResult:
        """Start some work, or show the next step if it is done."""
        if self._work is None:
            self._work = self.hass.async_create_task(work, f"{DOMAIN} {action}")
        else:
            work.close()
        if not self._work.done():
            return self.async_show_progress(
                step_id=step_id, progress_action=action, progress_task=self._work
            )
        return self.async_show_progress_done(next_step_id=f"{step_id}_done")

    async def async_step_analyze_done(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Check if everything went well."""
        assert self._work is not None
        work, self._work = self._work, None
        if error := work.exception():
            LOGGER.error("The dashboard could not be read", exc_info=error)
            return self.async_abort(
                reason="failed", description_placeholders={"error": str(error)}
            )
        await self._async_show(work.result())
        return await self.async_step_result()

    async def _async_show(self, analysis: Analysis) -> None:
        """Remember what the next steps show."""
        texts = await Texts.async_create(self.hass)
        self._saved.decisions = saved_decisions(analysis.result.decisions, texts)
        self._useful = _is_useful(analysis)
        self._analysis = analysis
        self._texts = {
            "dashboard": self._titles[self._data[CONF_SOURCE]],
            "summary": _summary(analysis, texts),
            "details": _details(analysis, texts),
        }
        self._labels = {
            item.fingerprint: finding_label(item, texts)
            for item in (*(analysis.findings or ()), *analysis.accepted)
        }

    async def async_step_result(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show what was found, before anything is written."""
        self._searched = False
        options = ["solve"] if self._findings() else []
        if self._useful:
            options += ["target", "yaml"]
        if self._texts["details"]:
            options.append("details")
        if self._labels:
            options.append("accept")
        if await self._async_can_undo():
            options.append("undo")
        return self.async_show_menu(
            step_id="result",
            menu_options=[*options, "user"],
            description_placeholders=self._texts,
        )

    async def async_step_details(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show the complete list, which can be long."""
        return self.async_show_menu(
            step_id="details",
            menu_options=["result"],
            description_placeholders=self._texts,
        )

    # Or solve the findings one by one, without a new dashboard

    def _findings(self) -> list[Finding]:
        """Return all open findings."""
        return (self._analysis.findings if self._analysis else None) or []

    async def _async_can_undo(self) -> bool:
        """Return True if the last change of the original can be taken back."""
        if self._data[CONF_GOAL] != Goal.CHECK:
            return False
        source = self._data[CONF_SOURCE]
        changes = self._get_entry().runtime_data.store.applied.get(source)
        current = await home.async_load(self.hass, source)
        return bool(changes and current and changes[-1].undo(current))

    async def async_step_solve(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose a finding to see its solution."""
        findings = {item.fingerprint: item for item in self._findings()}
        if user_input is not None and user_input[CONF_FINDING] in findings:
            self._finding = user_input[CONF_FINDING]
            self._number = 0
            return await self.async_step_solution()
        selector = SelectSelector(
            SelectSelectorConfig(
                options=[
                    item
                    for item in self._finding_options()
                    if item["value"] in findings
                ],
                mode=SelectSelectorMode.LIST,
            )
        )
        return self.async_show_form(
            step_id="solve",
            data_schema=probatio.Schema({probatio.Required(CONF_FINDING): selector}),
            last_step=False,
        )

    async def async_step_solution(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show the code for a finding, or apply the suggestion right away."""
        finding = next(
            item for item in self._findings() if item.fingerprint == self._finding
        )
        errors = {}
        if user_input is not None:
            step = Step(user_input[CONF_ACTION])
            if step is Step.BACK:
                return await self.async_step_result()
            if step is Step.NEXT:
                self._number = (self._number + 1) % len(finding.snippets)
            else:
                try:
                    return await self._async_solve(step)
                except HomeAssistantError as error:
                    LOGGER.info("The suggestion was not applied: %s", error)
                    errors["base"] = "not_applied"
        texts = await Texts.async_create(self.hass)
        steps = [Step.BACK, Step.ACCEPT]
        source = self._data[CONF_SOURCE]
        if finding.edits and home.is_editable(self.hass, source):
            steps.insert(0, Step.APPLY)
        fields: dict[Any, Any] = {}
        suggested = {}
        code = ""
        if finding.snippets:
            snippet = finding.snippets[self._number]
            code = snippet_text(snippet, texts)
            if (count := len(finding.snippets)) > 1:
                steps.insert(0, Step.NEXT)
                code = f"{self._number + 1} / {count} – {code}"
            if snippet.code is not None:
                # The frontend shows an object as YAML.
                fields[probatio.Optional(CONF_CODE)] = ObjectSelector()
                suggested[CONF_CODE] = snippet.code
        fields[
            probatio.Required(
                CONF_ACTION,
                default=(Step.NEXT if Step.NEXT in steps else Step.BACK).value,
            )
        ] = SelectSelector(
            SelectSelectorConfig(
                options=[item.value for item in steps],
                mode=SelectSelectorMode.LIST,
                translation_key="solution",
            )
        )
        return self.async_show_form(
            step_id="solution",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields), suggested
            ),
            errors=errors,
            description_placeholders={
                "title": self._labels[self._finding],
                "finding": finding_text(finding, texts),
                "code": code,
            },
            last_step=False,
        )

    async def _async_solve(self, step: Step) -> SubentryFlowResult:
        """Apply or accept the chosen finding, and check the dashboard again."""
        store = self._get_entry().runtime_data.store
        source = self._data[CONF_SOURCE]
        if step is Step.APPLY:
            assert self._analysis is not None
            await async_apply_finding(
                self.hass, store, source, self._analysis, self._finding
            )
        else:
            store.accepted[source] = {
                **store.accepted.get(source, {}),
                self._finding: Acceptance(),
            }
            await store.async_save()
        await self._async_show(await self._async_calculate())
        return await self.async_step_result()

    async def async_step_undo(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Take the last change of the original back, after a last question."""
        store = self._get_entry().runtime_data.store
        source = self._data[CONF_SOURCE]
        if user_input is None:
            return self.async_show_form(
                step_id="undo",
                data_schema=probatio.Schema({}),
                description_placeholders={"title": store.applied[source][-1].title},
                last_step=False,
            )
        try:
            await async_undo_change(self.hass, store, source)
            await self._async_show(await self._async_calculate())
        except HomeAssistantError as error:
            return self.async_abort(
                reason="failed", description_placeholders={"error": str(error)}
            )
        return await self.async_step_result()

    async def async_step_accept(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose the findings which are fine as they are."""
        store = self._get_entry().runtime_data.store
        source = self._data[CONF_SOURCE]
        accepted = store.active(source)
        if user_input is not None:
            # Others can come back, for example if a device is offline again.
            chosen = {*accepted.keys() - self._labels, *user_input[CONF_ACCEPTED]}
            store.accepted[source] = {
                item: accepted.get(item, Acceptance()) for item in sorted(chosen)
            }
            await store.async_save()
            await self._async_show(await self._async_calculate())
            return await self.async_step_result()
        options = self._finding_options()
        return self.async_show_form(
            step_id="accept",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        CONF_ACCEPTED,
                        default=[item for item in accepted if item in self._labels],
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    # Step 3: where to write the new dashboard

    async def async_step_target(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose an empty dashboard. An integration cannot create one itself."""
        targets = await self._async_empty_dashboards()
        if not targets:
            # Without a hint, the same step again looks as if nothing had happened.
            hint = ""
            if self._searched:
                texts = await Texts.async_create(self.hass)
                hint = f"{texts.option('board', 'no_target')}\n\n"
            self._searched = True
            return self.async_show_menu(
                step_id="no_target",
                menu_options=["target", "yaml", "result"],
                description_placeholders={"hint": hint},
            )
        # Somebody could have used the dashboard in the meantime.
        if user_input is not None and user_input[CONF_TARGET] in targets:
            return await self._async_finish(user_input[CONF_TARGET])
        return self.async_show_form(
            step_id="target",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_TARGET, default=next(iter(targets))
                    ): _options(targets)
                }
            ),
        )

    async def async_step_no_target(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Look for an empty dashboard again."""
        return await self.async_step_target()

    async def _async_empty_dashboards(self) -> dict[str, str]:
        """Return the titles of all dashboards which can be written."""
        return {
            item.path: item.title
            for item in await home.async_list(self.hass)
            if item.editable and item.empty and item.path not in self._targets()
        }

    # Or without a project: the code for a dashboard the user creates

    async def async_step_yaml(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask for the address, because links in the new dashboard contain it."""
        errors = {}
        if user_input is None:
            address = next(iter(await self._async_empty_dashboards()), "")
            user_input = {CONF_ADDRESS: address}
        else:
            address = _address(user_input[CONF_ADDRESS])
            if not _ADDRESS.fullmatch(address):
                errors[CONF_ADDRESS] = "invalid_address"
            elif address == self._data[CONF_SOURCE]:
                errors[CONF_ADDRESS] = "original_address"
            else:
                return await self._async_show_code(address)
        schema = probatio.Schema({probatio.Required(CONF_ADDRESS): TextSelector()})
        return self.async_show_form(
            step_id="yaml",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            last_step=False,
        )

    async def _async_show_code(self, address: str) -> SubentryFlowResult:
        """Show the new dashboard with all recommendations. Nothing is written."""
        try:
            analysis = await self._async_calculate({CONF_TARGET: address})
        except HomeAssistantError as error:
            LOGGER.error("The YAML could not be created", exc_info=error)
            return self.async_abort(
                reason="failed", description_placeholders={"error": str(error)}
            )
        # The frontend shows an object as YAML.
        schema = probatio.Schema({probatio.Optional(CONF_CODE): ObjectSelector()})
        return self.async_show_form(
            step_id="yaml_code",
            data_schema=self.add_suggested_values_to_schema(
                schema, {CONF_CODE: analysis.result.config}
            ),
            description_placeholders={"link": f"/{address}"},
            last_step=False,
        )

    async def async_step_yaml_code(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Go back after the code was copied. Changes to it have no effect."""
        return await self.async_step_result()

    async def _async_finish(self, target: str) -> SubentryFlowResult:
        """Create the project. The dashboard is written as soon as its entities exist."""
        key = ulid_now()
        store = self._get_entry().runtime_data.store
        store.projects[key] = self._saved
        await store.async_save()
        texts = await Texts.async_create(self.hass)
        goal = texts.option("goal_short", self._data[CONF_GOAL])
        return self.async_create_entry(
            title=f"{self._titles[self._data[CONF_SOURCE]]}: {goal}",
            data={**self._data, CONF_TARGET: target},
            unique_id=key,
            description_placeholders={
                "decisions": f"/{target}/{DECISIONS_PATH}",
                "report": f"/{target}/{REPORT_PATH}",
            },
        )

    # An existing project

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show the state of a project."""
        entry: ToolsConfigEntry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        project = self._project()
        texts = await Texts.async_create(self.hass)
        answers = "\n".join(
            f"- {item.title}: **{project.answer(item).upper()}**"
            for item in project.saved.decisions
        )
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=[
                *(["findings"] if project.goal is Goal.CHECK else []),
                "rewrite",
                "finish",
            ],
            description_placeholders={
                "title": project.subentry.title,
                "answers": answers or texts.option("board", "no_decisions"),
                "decisions": f"/{project.target}/{DECISIONS_PATH}",
                "report": f"/{project.target}/{REPORT_PATH}",
            },
        )

    def _project(self) -> Project:
        """Return the project of this flow."""
        entry: ToolsConfigEntry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        return entry.runtime_data.projects[subentry.subentry_id]

    def _finding_options(self) -> list[SelectOptionDict]:
        """Return all findings to choose from."""
        return [
            SelectOptionDict(value=value, label=label)
            for value, label in self._labels.items()
        ]

    async def async_step_findings(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose a finding to accept it, or to write a note."""
        if user_input is not None:
            self._finding = user_input[CONF_FINDING]
            return await self.async_step_finding()
        try:
            analysis = await self._project().async_analyze()
        except HomeAssistantError as error:
            return self.async_abort(
                reason="failed", description_placeholders={"error": str(error)}
            )
        texts = await Texts.async_create(self.hass)
        self._labels = {
            item.fingerprint: finding_label(item, texts)
            for item in (*(analysis.findings or ()), *analysis.accepted)
        }
        if not self._labels:
            return self.async_abort(reason="no_findings")
        selector = SelectSelector(
            SelectSelectorConfig(
                options=self._finding_options(), mode=SelectSelectorMode.LIST
            )
        )
        return self.async_show_form(
            step_id="findings",
            data_schema=probatio.Schema({probatio.Required(CONF_FINDING): selector}),
            last_step=False,
        )

    async def async_step_finding(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Decide what happens to a finding."""
        project = self._project()
        if user_input is not None:
            status = Status(user_input[CONF_STATE])
            days = int(user_input[ATTR_DAYS]) if status is Status.SNOOZED else None
            new = acceptance(user_input.get(ATTR_NOTE, ""), days)
            try:
                await project.async_accept(
                    self._finding, None if status is Status.OPEN else new
                )
            except HomeAssistantError as error:
                return self.async_abort(
                    reason="failed", description_placeholders={"error": str(error)}
                )
            return self.async_abort(reason="finding_saved")
        store = self._get_entry().runtime_data.store
        current = store.active(project.source).get(self._finding)
        status = Status.OPEN
        if current:
            status = Status.SNOOZED if current.until else Status.ACCEPTED
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_STATE,
                    default=(status if current else Status.ACCEPTED).value,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[item.value for item in Status],
                        mode=SelectSelectorMode.LIST,
                        translation_key="finding_state",
                    )
                ),
                probatio.Required(ATTR_DAYS, default=SNOOZE_DAYS): NumberSelector(
                    NumberSelectorConfig(min=1, max=365, mode=NumberSelectorMode.BOX)
                ),
                probatio.Optional(ATTR_NOTE): TextSelector(
                    TextSelectorConfig(multiline=True)
                ),
            }
        )
        return self.async_show_form(
            step_id="finding",
            data_schema=self.add_suggested_values_to_schema(
                schema, {ATTR_NOTE: current.note if current else ""}
            ),
            description_placeholders={"finding": self._labels[self._finding]},
        )

    async def async_step_rewrite(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Read the original again, and write the new dashboard."""
        return self._show_work("rewrite", "rewriting", self._async_rewrite())

    async def _async_rewrite(self) -> None:
        """Measure again, and overwrite the new dashboard."""
        project = self._project()
        if project.goal is Goal.CHECK:
            project.saved.changes = await home.async_measure(
                self.hass, MEASURE_SECONDS, self.async_update_progress
            )
        await project.async_write(force=True)

    async def async_step_rewrite_done(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show if the dashboard was written."""
        assert self._work is not None
        if error := self._work.exception():
            if not isinstance(error, HomeAssistantError):
                LOGGER.error("The dashboard could not be written", exc_info=error)
            return self.async_abort(
                reason="failed", description_placeholders={"error": str(error)}
            )
        return self.async_abort(reason="rewritten")

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Remove the views to decide, after a last question."""
        if user_input is None:
            return self.async_show_form(
                step_id="finish", data_schema=probatio.Schema({})
            )
        subentry = self._get_reconfigure_subentry()
        self.hass.config_entries.async_remove_subentry(
            self._get_entry(), subentry.subentry_id
        )
        return self.async_abort(reason="finished")


def _address(text: str) -> str:
    """Return the path of a dashboard, also from a link to one of its views."""
    return urlsplit(text.strip()).path.strip("/").partition("/")[0]


def _is_useful(analysis: Analysis) -> bool:
    """Return True if there is a reason for a new dashboard."""
    if analysis.findings is not None:
        return bool(analysis.findings)
    return bool(analysis.result.converted or analysis.result.decisions)


def _summary(analysis: Analysis, texts: Texts) -> str:
    """Return the most important numbers."""
    if analysis.findings is not None:
        return findings_summary(analysis.findings, texts, len(analysis.accepted))
    if not _is_useful(analysis):
        return texts.option("report", "nothing_to_convert")
    known = frozenset(analysis.snapshot.entities)
    return coverage(
        analysis.result,
        len(analysis.source.get("views", ())),
        len(entity_ids(analysis.source, known) & known),
        texts,
    )


def _details(analysis: Analysis, texts: Texts) -> str:
    """Return the findings, or what has to be decided."""
    if analysis.findings is not None:
        return findings_list(analysis.findings, texts)
    parts = []
    if decisions := analysis.result.decisions:
        title = texts.option("board", "decisions")
        items = [
            f"- **{question_title(item, texts)}** – {places_text(item.places, texts)}"
            for item in decisions
        ]
        parts.append(f"**{title}**\n\n" + "\n".join(items))
    parts.extend(
        f"**{texts.option('report', f'{key}_title')}**\n\n{text}"
        for key, text in conversion_notes(analysis.result, texts)
        if key in ("unknown", "missing", "lost")
    )
    return "\n\n".join(parts)


def _options(titles: dict[str, str]) -> SelectSelector:
    """Return a list of dashboards to choose from."""
    names = list(titles.values())
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(
                    value=path,
                    label=title if names.count(title) == 1 else f"{title} ({path})",
                )
                for path, title in titles.items()
            ],
            mode=SelectSelectorMode.DROPDOWN,
        )
    )
