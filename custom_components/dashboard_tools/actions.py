"""Actions for the buttons in the report."""

from datetime import timedelta

import probatio

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_ACCEPT,
    ACTION_APPLY,
    ACTION_UNDO,
    ATTR_ACCEPTED,
    ATTR_DAYS,
    ATTR_FINDING,
    ATTR_NOTE,
    ATTR_PROJECT,
    DOMAIN,
)
from .project import Project, ToolsConfigEntry
from .store import Acceptance

_PROJECT = {probatio.Required(ATTR_PROJECT): cv.string}
_FINDING = {**_PROJECT, probatio.Required(ATTR_FINDING): cv.string}
_ACCEPT = {
    **_FINDING,
    probatio.Optional(ATTR_ACCEPTED, default=True): cv.boolean,
    probatio.Optional(ATTR_DAYS): cv.positive_int,
    probatio.Optional(ATTR_NOTE, default=""): cv.string,
}


def acceptance(note: str = "", days: int | None = None) -> Acceptance:
    """Return how a finding is accepted, for some days or forever."""
    until = dt_util.utcnow() + timedelta(days=days) if days else None
    return Acceptance(note.strip(), until.isoformat() if until else None)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register all actions."""

    def project(call: ServiceCall) -> Project:
        """Return the project of a report."""
        entries: list[ToolsConfigEntry] = hass.config_entries.async_loaded_entries(
            DOMAIN
        )
        for entry in entries:
            for item in entry.runtime_data.projects.values():
                if item.key == call.data[ATTR_PROJECT]:
                    return item
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="project_missing"
        )

    async def accept(call: ServiceCall) -> None:
        """Accept a finding, hide it for some time, or show it again."""
        data = call.data
        await project(call).async_accept(
            data[ATTR_FINDING],
            acceptance(data[ATTR_NOTE], data.get(ATTR_DAYS))
            if data[ATTR_ACCEPTED]
            else None,
        )

    async def apply(call: ServiceCall) -> None:
        """Apply a suggestion to the original."""
        await project(call).async_apply(call.data[ATTR_FINDING])

    async def undo(call: ServiceCall) -> None:
        """Take the last change of the original back."""
        await project(call).async_undo()

    for name, action, schema in (
        (ACTION_ACCEPT, accept, _ACCEPT),
        (ACTION_APPLY, apply, _FINDING),
        (ACTION_UNDO, undo, _PROJECT),
    ):
        async_register_admin_service(
            hass, DOMAIN, name, action, probatio.Schema(schema)
        )
