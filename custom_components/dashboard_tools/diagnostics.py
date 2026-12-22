"""Diagnostics of the Dashboard Tools integration."""

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .project import ToolsConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ToolsConfigEntry
) -> dict[str, Any]:
    """Return all projects, and the versions of the rules."""
    runtime = entry.runtime_data
    return {
        "rules": {
            family.key: {
                "checked": family.checked_version,
                "below": family.below_version,
            }
            for family in runtime.rules.families.values()
        },
        "projects": [
            {
                "data": dict(project.subentry.data),
                **{
                    key: value
                    for key, value in asdict(project.saved).items()
                    if key != "changes"
                },
                "measured_entities": len(project.saved.changes),
            }
            for project in runtime.projects.values()
        ],
    }
