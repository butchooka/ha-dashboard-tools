"""Check, simplify, and convert dashboards. The original is only read."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .actions import async_register
from .const import CONF_TARGET, DOMAIN, LOGGER
from .issues import async_check_versions
from .project import (
    Project,
    Runtime,
    ToolsConfigEntry,
    async_remove_tool_views,
    project_subentries,
)
from .rules import load_rules
from .store import ProjectStore

PLATFORMS = [Platform.BUTTON, Platform.SELECT]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ToolsConfigEntry) -> None:
    """Set up all projects."""
    entry.async_on_unload(entry.add_update_listener(_async_updated))
    store = ProjectStore(hass)
    await store.async_load()
    runtime = Runtime(await hass.async_add_executor_job(load_rules), store)
    entry.runtime_data = runtime

    @callback
    def reload() -> None:
        hass.config_entries.async_schedule_reload(entry.entry_id)

    for subentry in project_subentries(entry):
        runtime.projects[subentry.subentry_id] = Project(
            hass, runtime, subentry, reload
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def started(hass: HomeAssistant) -> None:
        """Continue when all entities exist."""
        await async_check_versions(hass, entry)
        for project in runtime.projects.values():
            if project.saved.pending:
                try:
                    await project.async_write()
                except HomeAssistantError as err:
                    LOGGER.error("The new dashboard was not created: %s", err)
            entry.async_on_unload(project.async_start())

    entry.async_on_unload(async_at_started(hass, started))


async def async_unload_entry(hass: HomeAssistant, entry: ToolsConfigEntry) -> None:
    """Unload the integration."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ToolsConfigEntry) -> None:
    """Forget all answers. The new dashboards belong to the user."""
    for subentry in project_subentries(entry):
        await async_remove_tool_views(hass, subentry.data[CONF_TARGET])
    await ProjectStore(hass).async_remove()


async def _async_updated(hass: HomeAssistant, entry: ToolsConfigEntry) -> None:
    """Clean up after removed projects, and create the entities of new ones."""
    runtime = entry.runtime_data
    current = project_subentries(entry)
    existing = {subentry.subentry_id for subentry in current}
    for key, project in list(runtime.projects.items()):
        if key not in existing:
            runtime.projects.pop(key)
            await project.async_finish()
    await runtime.store.async_save({str(item.unique_id) for item in current})
    await hass.config_entries.async_reload(entry.entry_id)
