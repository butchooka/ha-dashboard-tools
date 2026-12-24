"""What the integration remembers after a restart."""

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, override

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_STORE_VERSION = 3


@dataclass(slots=True)
class SavedDecision:
    """What is needed to show a decision before the dashboard is read again."""

    key: str
    letters: list[str]
    default: str
    title: str


@dataclass(slots=True)
class Saved:
    """What is remembered about a project."""

    # Answers of the user
    choices: dict[str, str] = field(default_factory=dict)
    decisions: list[SavedDecision] = field(default_factory=list)
    # The new dashboard has to be written
    pending: bool = True
    # Checksum of what was written, to notice changes by the user
    written: str | None = None


@dataclass(slots=True)
class Acceptance:
    """A finding which the user does not want to change, or not now."""

    note: str = ""
    # Time at which the finding appears again, None for never
    until: str | None = None

    @property
    def end(self) -> datetime | None:
        """Return when the finding appears again."""
        return dt_util.parse_datetime(self.until) if self.until else None

    def is_active(self, now: datetime) -> bool:
        """Return False if the time is over."""
        return (end := self.end) is None or end > now


class _VersionedStore(Store[dict[str, Any]]):
    """Read files of older versions, too."""

    @override
    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Convert files of the first versions."""
        if old_major_version > _STORE_VERSION:
            raise NotImplementedError
        if old_major_version == 1:
            # There were only projects.
            old_data = {"projects": old_data, "accepted": {}}
        return {
            **old_data,
            "accepted": {
                path: {item: asdict(Acceptance()) for item in items}
                for path, items in old_data["accepted"].items()
            },
        }


class ProjectStore:
    """Remember the answers of all projects, and what belongs to the originals."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self._store = _VersionedStore(hass, _STORE_VERSION, DOMAIN)
        self.projects: dict[str, Saved] = {}
        # By the path of the original, they stay longer than a project.
        self.accepted: dict[str, dict[str, Acceptance]] = {}

    async def async_load(self) -> None:
        """Read the file."""
        content = await self._store.async_load() or {}
        for key, data in content.get("projects", {}).items():
            decisions = [SavedDecision(**item) for item in data.pop("decisions")]
            # Test versions have also stored the measured load.
            data.pop("changes", None)
            self.projects[key] = Saved(**data, decisions=decisions)
        self.accepted = {
            path: {key: Acceptance(**item) for key, item in items.items()}
            for path, items in content.get("accepted", {}).items()
        }

    async def async_save(self, wanted: set[str] | None = None) -> None:
        """Write the file. Only some projects stay if their keys are given."""
        if wanted is not None:
            self.projects = {
                key: saved for key, saved in self.projects.items() if key in wanted
            }
        await self._store.async_save(
            {
                "projects": {key: asdict(item) for key, item in self.projects.items()},
                "accepted": {
                    path: {key: asdict(item) for key, item in items.items()}
                    for path, items in self.accepted.items()
                    if items
                },
            }
        )

    async def async_remove(self) -> None:
        """Delete the file."""
        await self._store.async_remove()

    def active(self, path: str) -> dict[str, Acceptance]:
        """Return all findings of a dashboard which are accepted at the moment."""
        now = dt_util.utcnow()
        return {
            key: item
            for key, item in self.accepted.get(path, {}).items()
            if item.is_active(now)
        }
