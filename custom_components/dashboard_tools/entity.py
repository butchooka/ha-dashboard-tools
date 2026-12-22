"""Base for all entities."""

from typing import override

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .board import DECISIONS_PATH
from .const import DOMAIN
from .project import Project


class ProjectEntity(Entity):
    """An entity of a project."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, project: Project, key: str) -> None:
        """Initialize."""
        self._project = project
        self._attr_unique_id = f"{project.key}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, project.key)},
            name=project.subentry.title,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"homeassistant://{project.target}/{DECISIONS_PATH}",
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the project."""
        self.async_on_remove(
            self._project.async_add_listener(self.async_write_ha_state)
        )
