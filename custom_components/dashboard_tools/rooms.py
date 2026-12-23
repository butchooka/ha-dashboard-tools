"""Values of a room as texts, calculated in the same way as on the native area card."""

from collections.abc import Collection, Iterable
import re

from .neutral import comma_filter, state_template
from .snapshot import Entity, Snapshot

# These are added up. For all others, the value in the middle counts.
_TOTALS = {
    "apparent_power",
    "current",
    "energy",
    "gas",
    "monetary",
    "power",
    "reactive_energy",
    "reactive_power",
    "volume",
    "water",
}
# These entities measure something, too, but without a sensor for it.
_ATTRIBUTES = {
    ("temperature", "climate"): "current_temperature",
    ("humidity", "climate"): "current_humidity",
    ("humidity", "humidifier"): "current_humidity",
}
# Above this, nobody needs a decimal place.
_LARGE = 100
_ONE = re.compile(
    r"\{\{ states\('([\w.]+)', with_unit=True\)(?: \| replace\('\.', ','\))? \}\}"
)
_SEVERAL = re.compile(
    r"\{\{ \['([\w.]+)', [^\]]+\] \| select\('has_value'\) [^}]+ \}\} \S+"
)

_ALERT = r"is_state\('(binary_sensor\.\w+)', 'on'\) %\}[\w:-]+"
_ALERTS = re.compile(rf"\{{% if {_ALERT}(?:\{{% elif {_ALERT})*\{{% endif %\}}")
_ALERT_ICON = "mdi:alert-circle-outline"


def room_alerts(
    snapshot: Snapshot,
    area_id: str,
    classes: Iterable[str],
    excluded: Collection[str] = (),
) -> list[Entity]:
    """Return the sensors whose warnings the native card shows, in its order."""
    members = [
        entity
        for entity in snapshot.in_area(area_id)
        if entity.domain == "binary_sensor" and entity.entity_id not in excluded
    ]
    return [
        entity for name in classes for entity in members if entity.device_class == name
    ]


def alert_icon(sensor: Entity) -> str:
    """Return the icon for a warning."""
    return sensor.icon_on or sensor.icon or _ALERT_ICON


def alert_template(sensors: Iterable[Entity]) -> str:
    """Return a template with the icon of the first warning, or with nothing."""
    parts = [
        f"is_state('{sensor.entity_id}', 'on') %}}{alert_icon(sensor)}"
        for sensor in sensors
    ]
    return "{% if " + "{% elif ".join(parts) + "{% endif %}"


def alerts_of(template: object) -> list[str]:
    """Return the sensors of a template from above, nothing for all others."""
    if not isinstance(template, str) or not _ALERTS.fullmatch(template):
        return []
    return re.findall(_ALERT, template)


def room_values(
    snapshot: Snapshot,
    area_id: str,
    classes: Iterable[str],
    excluded: Collection[str] = (),
) -> tuple[list[str], bool]:
    """Return a template for each kind of sensor, and False if some values are missing.

    Kinds which the room does not have are left out, the native card does the same.
    """
    area = snapshot.areas.get(area_id)
    main = (
        {"temperature": area.temperature, "humidity": area.humidity}
        if area is not None
        else {}
    )
    members = [
        entity
        for entity in snapshot.in_area(area_id)
        if entity.entity_id not in excluded
    ]
    templates, complete = [], True
    for name in classes:
        if sensor := main.get(name):
            templates.append(_one(sensor, snapshot))
            continue
        sensors = [
            entity
            for entity in members
            if entity.domain == "sensor" and entity.device_class == name
        ]
        devices = {entity.device for entity in sensors if entity.device}
        if any(
            entity.attributes.get(_ATTRIBUTES.get((name, entity.domain), ""))
            is not None
            and entity.device not in devices
            for entity in members
        ):
            complete = False
        sensors = _with_one_unit(sensors)
        if len(sensors) == 1:
            templates.append(_one(sensors[0].entity_id, snapshot))
        elif sensors:
            templates.append(_several(sensors, name in _TOTALS, snapshot.language))
    return templates, complete


def sensor_of(template: str) -> str | None:
    """Return the first sensor of a template from above, None for all others."""
    found = _ONE.fullmatch(template) or _SEVERAL.fullmatch(template)
    return found[1] if found else None


def _with_one_unit(sensors: list[Entity]) -> list[Entity]:
    """Return the sensors with the same unit as the first one with a value."""
    order = sorted(sensors, key=lambda sensor: not sensor.available)
    return [sensor for sensor in sensors if sensor.unit == order[0].unit]


def _one(sensor: str, snapshot: Snapshot) -> str:
    """Return a template for a single sensor."""
    return state_template(f"'{sensor}'", snapshot.attributes(sensor), snapshot.language)


def _several(sensors: list[Entity], total: bool, language: str) -> str:
    """Return a template for several sensors."""
    names = ", ".join(f"'{sensor.entity_id}'" for sensor in sensors)
    digits = 0 if any(map(_is_large, sensors)) else 1
    steps = [
        f"[{names}]",
        "select('has_value')",
        "map('states')",
        "map('float')",
        "sum" if total else "median('–')",
        f"round({digits}, default='–')",
    ]
    comma = comma_filter(language) if digits else ""
    return f"{{{{ {' | '.join(steps)}{comma} }}}} {sensors[0].unit or ''}".rstrip()


def _is_large(sensor: Entity) -> bool:
    """Return True for values such as 1100 ppm."""
    try:
        return abs(float(sensor.state)) >= _LARGE
    except ValueError:
        return False
