"""What the integration remembers after a restart."""

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, override

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .rules import Config
from .walk import checksum

_STORE_VERSION = 3
# Older changes stay, they only cannot be taken back any more.
_MAX_CHANGES = 20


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
    # Changes of entities per minute
    changes: dict[str, float] = field(default_factory=dict)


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


@dataclass(slots=True)
class SavedView:
    """A view before a change, and how to recognize it after the change."""

    number: int
    before: Config
    after: str


@dataclass(slots=True)
class AppliedChange:
    """A suggestion which was applied to the original."""

    title: str
    time: str
    views: list[SavedView]

    @classmethod
    def between(cls, title: str, old: Config, new: Config) -> AppliedChange:
        """Remember the views which are different."""
        pairs = zip(old["views"], new["views"], strict=True)
        return cls(
            title,
            dt_util.utcnow().isoformat(),
            [
                SavedView(number, before, checksum(after))
                for number, (before, after) in enumerate(pairs)
                if before != after
            ],
        )

    def undo(self, config: Config) -> Config | None:
        """Return the dashboard from before, None if a view was changed since then.

        Other views keep all their changes.
        """
        views = list(config.get("views", ()))
        for view in self.views:
            if view.number >= len(views) or checksum(views[view.number]) != view.after:
                return None
            views[view.number] = view.before
        return {**config, "views": views}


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
            "applied": {},
        }


class ProjectStore:
    """Remember the answers of all projects, and what belongs to the originals."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self._store = _VersionedStore(hass, _STORE_VERSION, DOMAIN)
        self.projects: dict[str, Saved] = {}
        # Both by the path of the original, they stay longer than a project.
        self.accepted: dict[str, dict[str, Acceptance]] = {}
        self.applied: dict[str, list[AppliedChange]] = {}

    async def async_load(self) -> None:
        """Read the file."""
        content = await self._store.async_load() or {}
        for key, data in content.get("projects", {}).items():
            decisions = [SavedDecision(**item) for item in data.pop("decisions")]
            self.projects[key] = Saved(**data, decisions=decisions)
        self.accepted = {
            path: {key: Acceptance(**item) for key, item in items.items()}
            for path, items in content.get("accepted", {}).items()
        }
        self.applied = {
            path: [
                AppliedChange(
                    item["title"],
                    item["time"],
                    [SavedView(**view) for view in item["views"]],
                )
                for item in items
            ]
            for path, items in content.get("applied", {}).items()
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
                "applied": {
                    path: [asdict(item) for item in items]
                    for path, items in self.applied.items()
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

    def remember(self, path: str, change: AppliedChange) -> None:
        """Add a change of an original."""
        self.applied[path] = [*self.applied.get(path, ()), change][-_MAX_CHANGES:]
