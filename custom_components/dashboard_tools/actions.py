"""Actions for the buttons in the report."""

import probatio

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .const import ACTION_ACCEPT, ATTR_ACCEPTED, ATTR_FINDING, ATTR_PROJECT, DOMAIN
from .project import ToolsConfigEntry

_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_PROJECT): cv.string,
        probatio.Required(ATTR_FINDING): cv.string,
        probatio.Optional(ATTR_ACCEPTED, default=True): cv.boolean,
    }
)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register all actions."""

    async def accept(call: ServiceCall) -> None:
        """Accept a finding, or show it again."""
        entries: list[ToolsConfigEntry] = hass.config_entries.async_loaded_entries(
            DOMAIN
        )
        for entry in entries:
            for project in entry.runtime_data.projects.values():
                if project.key == call.data[ATTR_PROJECT]:
                    await project.async_accept(
                        call.data[ATTR_FINDING], call.data[ATTR_ACCEPTED]
                    )
                    return
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="project_missing"
        )

    async_register_admin_service(hass, DOMAIN, ACTION_ACCEPT, accept, _SCHEMA)
