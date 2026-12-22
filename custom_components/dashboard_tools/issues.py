"""Tell the user if a card is newer than what is known about it."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from . import home
from .const import DOMAIN
from .project import ToolsConfigEntry

ISSUE_RULES_OUTDATED = "rules_outdated"


async def async_check_versions(hass: HomeAssistant, entry: ToolsConfigEntry) -> None:
    """Compare all installed versions with the rules."""
    snapshot = await home.async_snapshot(hass)
    with ir.async_refresh_issues(
        hass,
        DOMAIN,
        issue_id_pattern=f"{ISSUE_RULES_OUTDATED}_",
        config_entry_id=entry.entry_id,
    ):
        for family in entry.runtime_data.rules.families.values():
            version = snapshot.versions.get(family.repository.lower())
            if family.key == "native":
                version = snapshot.home_assistant
            if version is None or not family.newer(version):
                continue
            ir.async_create_issue(
                hass,
                DOMAIN,
                f"{ISSUE_RULES_OUTDATED}_{family.key}",
                config_entry_id=entry.entry_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_RULES_OUTDATED,
                translation_placeholders={
                    "name": family.name,
                    "version": version,
                    "checked": family.checked_version,
                },
            )
