"""Buttons for a project."""

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ProjectEntity
from .project import ToolsConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ToolsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons of all projects."""
    for key, project in entry.runtime_data.projects.items():
        async_add_entities(
            [FinishButton(project, "finish"), RefreshButton(project, "refresh")],
            config_subentry_id=key,
        )


class FinishButton(ProjectEntity, ButtonEntity):
    """Remove the views to decide, and the project. The new dashboard stays."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "finish"

    @override
    async def async_press(self) -> None:
        """Finish the project. Removing it also cleans up the dashboard."""
        entry = self.platform.config_entry
        assert entry is not None
        self.hass.config_entries.async_remove_subentry(
            entry, self._project.subentry.subentry_id
        )


class RefreshButton(ProjectEntity, ButtonEntity):
    """Read the original again, for example after a correction."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "refresh"

    @override
    async def async_press(self) -> None:
        """Write the new dashboard. Changes by hand are not overwritten."""
        await self._project.async_write()
