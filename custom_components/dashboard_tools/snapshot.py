"""What Home Assistant knows about entities, devices, and resources at one moment."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

UNAVAILABLE = ("unavailable", "unknown")


@dataclass(frozen=True, slots=True)
class Entity:
    """An entity with everything the checks and filters need."""

    entity_id: str
    name: str = ""
    state: str = "unavailable"
    attributes: Mapping[str, Any] = field(default_factory=dict)
    last_changed: datetime | None = None
    # What the frontend shows if a card has no icon of its own
    icon: str | None = None
    # The same while a binary sensor is on
    icon_on: str | None = None
    area: str | None = None
    floor: str | None = None
    device: str | None = None
    integration: str | None = None
    labels: frozenset[str] = frozenset()
    category: str | None = None
    hidden_by: str | None = None
    config_entry: str | None = None
    # Some entities have no unique ID, others are disabled.
    registered: bool = True
    has_state: bool = True

    @property
    def domain(self) -> str:
        """Return the domain."""
        return self.entity_id.partition(".")[0]

    @property
    def device_class(self) -> str | None:
        """Return the device class."""
        return self.attributes.get("device_class")

    @property
    def unit(self) -> str | None:
        """Return the unit of the state."""
        return self.attributes.get("unit_of_measurement")

    @property
    def available(self) -> bool:
        """Return True if there is a value at the moment."""
        return self.state not in UNAVAILABLE


@dataclass(frozen=True, slots=True)
class Device:
    """A device."""

    device_id: str
    name: str
    manufacturer: str | None = None
    model: str | None = None
    # The name before the user has changed it
    own_name: str | None = None


@dataclass(frozen=True, slots=True)
class Area:
    """An area."""

    area_id: str
    name: str
    floor: str | None = None
    icon: str | None = None
    temperature: str | None = None
    humidity: str | None = None
    picture: str | None = None


@dataclass(frozen=True, slots=True)
class Resource:
    """A file with additional cards."""

    url: str
    # Size and names of the elements, None if the file could not be read
    size: int | None = None
    elements: frozenset[str] | None = None

    @property
    def name(self) -> str:
        """Return the file name without its ending."""
        file = self.url.partition("?")[0].rpartition("/")[2]
        return file.partition(".")[0]

    @property
    def folder(self) -> str:
        """Return the name of the folder, that is the repository of a card."""
        parts = self.url.partition("?")[0].split("/")
        return parts[-2] if len(parts) > 1 else ""

    @property
    def from_marketplace(self) -> bool:
        """Return True if the marketplace has installed it."""
        return self.url.startswith(("/hacsfiles/", "/local/community/"))


@dataclass(slots=True)
class Snapshot:
    """The state of Home Assistant while a dashboard is checked or converted."""

    entities: dict[str, Entity] = field(default_factory=dict)
    devices: dict[str, Device] = field(default_factory=dict)
    areas: dict[str, Area] = field(default_factory=dict)
    floors: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    resources: list[Resource] = field(default_factory=list)
    # Installed version of each repository on GitHub, in lower case
    versions: dict[str, str] = field(default_factory=dict)
    home_assistant: str = ""
    language: str = "en"
    now: datetime | None = None
    # Changes per minute of all entities, None if they were not measured
    changes: dict[str, float] | None = None
    # Types of custom cards which any dashboard uses, and how often
    used_types: dict[str, int] = field(default_factory=dict)
    # Keys such as card_mod which any dashboard uses
    used_keys: frozenset[str] = frozenset()

    def attributes(self, entity_id: str) -> Mapping[str, Any]:
        """Return the attributes of an entity."""
        entity = self.entities.get(entity_id)
        return entity.attributes if entity else {}

    def icon(self, entity_id: str) -> str | None:
        """Return the usual icon of an entity."""
        entity = self.entities.get(entity_id)
        return entity.icon if entity else None

    def name(self, entity_id: str) -> str:
        """Return the name of an entity, or its ID."""
        entity = self.entities.get(entity_id)
        return entity.name if entity and entity.name else entity_id

    def rate(self, entity_ids: Iterable[str]) -> float:
        """Return how often any of the entities changes per minute."""
        changes = self.changes or {}
        return sum(changes.get(entity_id, 0.0) for entity_id in set(entity_ids))

    def in_area(self, area: str) -> list[Entity]:
        """Return the visible entities of an area."""
        return [
            entity
            for entity in self.entities.values()
            if entity.area == area
            and entity.has_state
            and not entity.category
            and not entity.hidden_by
        ]
