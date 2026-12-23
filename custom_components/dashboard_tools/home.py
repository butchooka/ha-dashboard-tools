"""Collect what Home Assistant knows about entities, resources, and dashboards."""

import asyncio
from collections import Counter
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
import re
from typing import Any

from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.components.lovelace.const import MODE_STORAGE, ConfigNotFound
from homeassistant.const import EVENT_STATE_CHANGED, __version__ as HA_VERSION
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
    label_registry as lr,
)
from homeassistant.helpers.icon import async_get_icons
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .checks import TemplateUse
from .rules import Config
from .snapshot import Area, Device, Entity, Resource, Snapshot
from .walk import strings, walk

_GITHUB = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)")
_ELEMENT = re.compile(r"""["'`]([a-z][a-z0-9]*(?:-[a-z0-9]+)+)["'`]""")
_DEFINE = re.compile(r"customElements|custom-element|customElement")


@dataclass(frozen=True, slots=True)
class Dashboard:
    """A dashboard of Home Assistant."""

    path: str
    title: str
    # Only dashboards from the user interface can be changed.
    editable: bool
    empty: bool


def _dashboards(hass: HomeAssistant) -> dict[str, Any]:
    """Return all dashboards by their path."""
    data = hass.data.get(LOVELACE_DATA)
    if data is None:
        return {}
    # The one without a path is only a fallback of old versions.
    return {path: item for path, item in data.dashboards.items() if path is not None}


async def async_load(hass: HomeAssistant, path: str) -> Config | None:
    """Return a copy of a dashboard, or None if it does not exist.

    Home Assistant hands out its own object, so it must never be changed directly.
    """
    if (dashboard := _dashboards(hass).get(path)) is None:
        return None
    try:
        return deepcopy(dict(await dashboard.async_load(False)))
    except ConfigNotFound:
        return {"views": []}


def is_editable(hass: HomeAssistant, path: str) -> bool:
    """Return True if the user interface can change a dashboard."""
    dashboard = _dashboards(hass).get(path)
    return dashboard is not None and dashboard.mode == MODE_STORAGE


async def async_save(hass: HomeAssistant, path: str, config: Config) -> None:
    """Write a dashboard."""
    if (dashboard := _dashboards(hass).get(path)) is None:
        raise HomeAssistantError(f"The dashboard {path} does not exist")
    await dashboard.async_save(config)


async def async_list(hass: HomeAssistant) -> list[Dashboard]:
    """Return all dashboards which consist of cards."""
    result = []
    for path, item in _dashboards(hass).items():
        config = await async_load(hass, path)
        if config is None or "strategy" in config:
            continue
        settings = item.config or {}
        result.append(
            Dashboard(
                path,
                str(settings.get("title") or path),
                item.mode == MODE_STORAGE,
                is_empty(config),
            )
        )
    return sorted(result, key=lambda dashboard: dashboard.title.lower())


def is_empty(config: Config) -> bool:
    """Return True if a dashboard has no cards of the user yet.

    Home Assistant puts a single heading into each new dashboard. Its text depends on
    the language, so only its form is compared.
    """
    nodes = list(islice(walk(config), 2))
    if not nodes:
        return True
    return (
        len(nodes) == 1
        and len(config["views"]) == 1
        and nodes[0].path == ("views", 0, "sections", 0, "cards", 0)
        and nodes[0].type == "heading"
        and set(nodes[0].config) == {"type", "heading"}
    )


async def async_measure(
    hass: HomeAssistant, seconds: float, progress: Callable[[float], None]
) -> dict[str, float]:
    """Count the changes of all entities for some time, and return them per minute."""
    counter: Counter[str] = Counter()

    @callback
    def count(event: Event[EventStateChangedData]) -> None:
        counter[event.data["entity_id"]] += 1

    remove = hass.bus.async_listen(EVENT_STATE_CHANGED, count)
    try:
        steps = 10
        for step in range(steps):
            progress(step / steps)
            await asyncio.sleep(seconds / steps)
    finally:
        remove()
    return {item: value * 60 / seconds for item, value in counter.items()}


async def async_snapshot(
    hass: HomeAssistant, changes: dict[str, float] | None = None
) -> Snapshot:
    """Return everything the checks and the conversion need."""
    devices, areas = dr.async_get(hass), ar.async_get(hass)
    registry = er.async_get(hass)
    icons = await _Icons.async_create(hass)
    result = Snapshot(
        home_assistant=HA_VERSION,
        language=hass.config.language,
        now=dt_util.utcnow(),
        changes=changes,
        devices={
            device.id: Device(
                device.id,
                device.name_by_user or device.name or "",
                device.manufacturer,
                device.model,
                device.name,
            )
            for device in devices.devices
        },
        areas={
            area.id: Area(
                area.id,
                area.name,
                area.floor_id,
                area.icon,
                area.temperature_entity_id,
                area.humidity_entity_id,
                area.picture,
            )
            for area in areas.areas.values()
        },
        floors={
            floor.floor_id: floor.name for floor in fr.async_get(hass).floors.values()
        },
        labels={
            label.label_id: label.name for label in lr.async_get(hass).labels.values()
        },
    )

    def details(entry: er.RegistryEntry | None) -> dict[str, Any]:
        """Return what the registry knows about an entity."""
        if entry is None:
            return {"registered": False}
        device = devices.async_get(entry.device_id) if entry.device_id else None
        area_id = entry.area_id or (device.area_id if device else None)
        area = areas.async_get_area(area_id) if area_id else None
        return {
            "area": area_id,
            "floor": area.floor_id if area else None,
            "device": entry.device_id,
            "integration": entry.platform,
            "labels": frozenset({*entry.labels, *(device.labels if device else ())}),
            "category": entry.entity_category,
            "hidden_by": entry.hidden_by,
            "config_entry": entry.config_entry_id,
        }

    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        result.entities[state.entity_id] = Entity(
            state.entity_id,
            state.name,
            state.state,
            state.attributes,
            state.last_changed,
            icon=icons.icon(state.attributes, state.entity_id, entry),
            icon_on=icons.icon(state.attributes, state.entity_id, entry, "on")
            if state.entity_id.startswith("binary_sensor.")
            else None,
            **details(entry),
        )
        if state.entity_id.startswith("update."):
            found = _GITHUB.match(str(state.attributes.get("release_url") or ""))
            version = state.attributes.get("installed_version")
            if found and version:
                result.versions[found[1].lower()] = str(version)
    # Disabled entities have no state, but they exist.
    for entry in registry.entities.values():
        if entry.entity_id not in result.entities:
            name = entry.name or entry.original_name or entry.entity_id
            result.entities[entry.entity_id] = Entity(
                entry.entity_id,
                name,
                attributes={
                    "friendly_name": name,
                    "device_class": entry.device_class or entry.original_device_class,
                },
                icon=entry.icon or entry.original_icon,
                has_state=False,
                **details(entry),
            )
    await _async_add_dashboards(hass, result)
    result.resources = await _async_resources(hass)
    return result


async def _async_add_dashboards(hass: HomeAssistant, snapshot: Snapshot) -> None:
    """Count the custom cards in all dashboards."""
    keys: set[str] = set()
    for path in _dashboards(hass):
        config = await async_load(hass, path) or {}
        for found, text in strings(config):
            if text.startswith("custom:"):
                snapshot.used_types[text] = snapshot.used_types.get(text, 0) + 1
            keys.update(str(key) for key in found)
    snapshot.used_keys = frozenset(keys)


async def _async_resources(hass: HomeAssistant) -> list[Resource]:
    """Return all files with additional cards, and the elements they define."""
    data = hass.data.get(LOVELACE_DATA)
    if data is None or data.resources is None:
        return []
    # This also loads the list if nobody has opened a dashboard yet.
    await data.resources.async_get_info()
    urls = [str(item.get("url", "")) for item in data.resources.async_items() or ()]
    return await hass.async_add_executor_job(_read_resources, hass, urls)


def _read_resources(hass: HomeAssistant, urls: Iterable[str]) -> list[Resource]:
    """Look into the files, as far as they belong to the configuration."""
    base = Path(hass.config.path("www"))
    result = []
    for url in urls:
        name = url.partition("?")[0]
        path = None
        if name.startswith("/local/"):
            path = base / name.removeprefix("/local/")
        elif name.startswith("/hacsfiles/"):
            path = base / "community" / name.removeprefix("/hacsfiles/")
        if path is None or base not in path.resolve().parents or not path.is_file():
            result.append(Resource(url))
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        elements = frozenset(_ELEMENT.findall(text)) if _DEFINE.search(text) else None
        result.append(Resource(url, path.stat().st_size, elements))
    return result


class _Icons:
    """The usual icons, which the frontend shows if an entity has none of its own."""

    def __init__(self, components: dict[str, Any], entities: dict[str, Any]) -> None:
        """Initialize."""
        self._components = components
        self._entities = entities

    @classmethod
    async def async_create(cls, hass: HomeAssistant) -> _Icons:
        """Load the icons of all integrations."""
        return cls(
            await async_get_icons(hass, "entity_component"),
            await async_get_icons(hass, "entity"),
        )

    def icon(
        self,
        attributes: Any,
        entity_id: str,
        entry: er.RegistryEntry | None,
        state: str | None = None,
    ) -> str | None:
        """Return the icon of an entity in its normal state, or in another one."""

        def find(icons: dict[str, Any]) -> str | None:
            found = icons.get("state", {}).get(state) or icons.get("default")
            return str(found) if found else None

        domain = entity_id.partition(".")[0]
        own = (entry.icon if entry else None) or attributes.get("icon")
        if own:
            return str(own)
        if entry and entry.translation_key:
            icons = self._entities.get(entry.platform, {}).get(domain, {})
            if found := find(icons.get(entry.translation_key, {})):
                return found
        icons = self._components.get(domain, {})
        device_class = str(attributes.get("device_class") or "_")
        return find(icons.get(device_class, icons.get("_", {})))


@callback
def async_read_templates(hass: HomeAssistant, config: Config) -> dict[str, TemplateUse]:
    """Find out for each template of a dashboard what it depends on."""
    result: dict[str, TemplateUse] = {}
    everything = frozenset(hass.states.async_entity_ids())
    for _, text in strings(config):
        if text in result or ("{{" not in text and "{%" not in text):
            continue
        try:
            info = Template(text, hass).async_render_to_info(
                {"user": "", "config": {}, "entity": "", "area": ""},
                # Unknown variables of a card are no reason for a warning.
                log_fn=lambda level, message: None,
            )
        except TemplateError:
            continue
        if info.exception is not None:
            continue
        entities = set(info.entities)
        for domain in info.domains:
            entities.update(hass.states.async_entity_ids(domain))
        if info.all_states:
            entities = set(everything)
        value = info.result()
        result[text] = TemplateUse(
            frozenset(entities),
            bool(info.has_time),
            tuple(str(item) for item in value) if isinstance(value, list) else (),
        )
    return result
