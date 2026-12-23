"""Cards in a form which does not depend on a family."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
import re
from typing import Any

from .colors import color_template, plain_color
from .rules import CardRule, Config, Rules

ACTIONS = ("tap", "hold", "double_tap", "icon_tap", "icon_hold", "icon_double_tap")
# What a slider without further settings controls
_SLIDERS = {
    "climate": "target-temperature",
    "cover": "cover-position",
    "fan": "fan-speed",
    "input_number": "numeric-input",
    "light": "light-brightness",
    "media_player": "media-player-volume-slider",
    "number": "numeric-input",
}
# Without these, a card works like before and only looks different.
LOOKS = {"color", "picture", "vertical", "features_position", "icon", "subtitle"}

_MISSING = object()
SEPARATOR = " · "


@dataclass(slots=True)
class Item:
    """What a card or a badge shows, and what it can do."""

    kind: str
    # Properties such as entity, name, icon, color, content, and the actions
    values: dict[str, Any] = field(default_factory=dict)
    # Controls as native card features
    features: list[Config] = field(default_factory=list)
    # Size, position, and visibility, these keys are the same everywhere
    common: dict[str, Any] = field(default_factory=dict)
    # Keys without a counterpart, which change the look or do something
    dropped: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def entity(self) -> str:
        """Return the entity, or an empty text."""
        value = self.values.get("entity")
        return value if isinstance(value, str) else ""

    @property
    def domain(self) -> str:
        """Return the domain of the entity."""
        return self.entity.partition(".")[0]


@dataclass(slots=True)
class Written:
    """A card for another family, and what is missing compared to the original."""

    config: Config
    # Controls, actions, and contents which do not work any more
    lost: list[str] = field(default_factory=list)
    # Only the look is different
    changed: list[str] = field(default_factory=list)


def _get(config: Any, key: str) -> Any:
    """Return the value of a key, which can be nested with dots."""
    for part in key.split("."):
        if not isinstance(config, dict) or part not in config:
            return _MISSING
        config = config[part]
    return config


def _set(config: Config, key: str, value: Any) -> None:
    """Set the value of a key, which can be nested with dots."""
    *parents, last = key.split(".")
    for part in parents:
        config = config.setdefault(part, {})
    config[last] = value


def as_list(value: Any) -> list[Any]:
    """Return a list, also for a single value."""
    if value is None:
        return []
    return list(value) if isinstance(value, list | tuple) else [value]


def _plain(content: str) -> str:
    """Return the usual name of a content. Both spellings are allowed."""
    if content in ("last-changed", "last-updated", "last-triggered"):
        return content.replace("-", "_")
    return content


# Reading


def read(
    config: Config,
    rule: CardRule,
    rules: Rules,
    attributes: Mapping[str, Any] | None = None,
) -> Item:
    """Translate a card with the rule for its type.

    The attributes are the current ones of its entity.
    """
    item = Item(rule.kind or "")
    used = {"type", *rule.match}
    if rule.kind == "template":
        _read_templates(config, item)
        used |= {"primary", "secondary"}
    elif rule.kind == "heading":
        # The converter takes care of these.
        used |= {"subtitle", "sub_button"}
    for name, spec in rule.map.items():
        key = spec if isinstance(spec, str) else spec["key"]
        used.add(key.partition(".")[0])
        value = _get(config, key)
        if name == "color":
            value = plain_color(value)
        if isinstance(spec, str):
            if value not in (_MISSING, None, "", rule.defaults.get(key, _MISSING)):
                item.values[name] = value
        elif "value" in spec:
            if (spec.get("default") if value is _MISSING else value) == spec["value"]:
                item.values[name] = True
        elif value in (_MISSING, None, ""):
            continue
        elif spec["kind"] == "name":
            read_name(value, item)
        else:
            _read_content(value, spec, item)
    _read_features(config, rule, rules, item, attributes or {})
    used |= _feature_keys(rule)
    for key, value in config.items():
        if key in used or rule.defaults.get(key, _MISSING) == value:
            continue
        if key == "visibility":
            item.common[key] = with_entity(value, item.entity)
        elif key in rules.common_keys:
            item.common[key] = value
        elif key in rule.functions:
            item.functions.append(key)
        elif key in rule.lost or key in rules.extension_keys:
            item.dropped.append(key)
        else:
            item.unknown.append(key)
    return item


def read_name(value: Any, item: Item) -> None:
    """Read a name for which the card has no other choice than a template."""
    if name := value if (known := parse_name(value)) is None else known:
        item.values["name"] = name


def with_entity(conditions: Any, entity: str) -> list[Any]:
    """Name the entity in conditions which mean the one of their card.

    Only Home Assistant itself knows which one this is.
    """
    result = []
    for condition in as_list(conditions):
        if isinstance(condition, dict) and entity:
            if "conditions" in condition:
                inner = with_entity(condition["conditions"], entity)
                condition = {**condition, "conditions": inner}
            elif condition.get("condition", "state") in (
                "numeric_state",
                "state",
            ) and not condition.keys() & {"entity", "entity_id"}:
                condition = {"condition": "state", "entity": entity, **condition}
        result.append(condition)
    return result


def _read_content(value: Any, spec: Mapping[str, Any], item: Item) -> None:
    """Read what is shown below the name."""
    if spec["kind"] == "list":
        content = [_plain(str(part)) for part in as_list(value)]
    else:
        names = {target: name for name, target in spec["values"].items()}
        content = [
            names.get(part, _plain(part))
            for part in map(str, as_list(value))
            if part in names or spec.get("any")
        ]
    if content and content != ["state"]:
        item.values["content"] = content
    elif not content and spec.get("any"):
        item.values["hide_state"] = True


def _feature_keys(rule: CardRule) -> set[str]:
    """Return the keys of a card which belong to its controls."""
    keys = {"features"} if rule.native_features else set()
    if isinstance(rule.features, Mapping):
        for spec in rule.features.values():
            if "key" in spec:
                keys.add(spec["key"])
            if "sub" in spec:
                keys |= {"sub_button", "button_type", "light_slider_type"}
                keys.add("cover_slider_type")
    return keys


def _read_features(
    config: Config,
    rule: CardRule,
    rules: Rules,
    item: Item,
    attributes: Mapping[str, Any],
) -> None:
    """Read the controls of a card."""
    if rule.native_features:
        item.features.extend(
            dict(feature)
            for feature in config.get("features") or ()
            if isinstance(feature, dict)
        )
    if not isinstance(rule.features, Mapping):
        # A card which always has the same controls
        item.features[:0] = [dict(feature) for feature in rule.features]
        return
    subs = sub_buttons(config)
    if config.get("card_type") == "button":
        _read_button(config, item)
    for name, spec in rule.features.items():
        if not rules.feature_suits(name, item.domain):
            continue
        feature = _read_feature(name, spec, config, subs, item)
        if feature is None:
            continue
        # Everything that is possible is also the default.
        everything = attributes.get(spec.get("attribute", ""))
        if everything and feature.get(spec.get("option", "")) == list(everything):
            feature = {"type": name}
        item.features.append(feature)
    for button in list(subs):
        slider = _SLIDERS.get(item.domain)
        if (
            button.get("sub_button_type") == "slider"
            and slider
            and _is_own(button, item)
        ):
            subs.remove(button)
            if slider not in [feature["type"] for feature in item.features]:
                item.features.append({"type": slider})
    # All other small buttons have to be converted on their own.
    if left := [button for button in subs if _does_something(button, item)]:
        item.values["buttons"] = left


def _is_own(button: Config, item: Item) -> bool:
    """Return True if a small button belongs to the entity of its card."""
    return button.get("entity") in (None, item.entity)


def _does_something(button: Config, item: Item) -> bool:
    """Return False for a button which only opens the same dialog as the card."""
    return not _is_own(button, item) or any(
        value and key.endswith(("_action", "_content", "_attribute", "_state"))
        for key, value in button.items()
    )


def _read_button(config: Config, item: Item) -> None:
    """Only one of the types of a button shows the state without being told to."""
    if (
        config.get("button_type", "switch") != "state"
        and "state_content" not in config
        and not config.get("show_state")
    ):
        item.values["hide_state"] = True


def _read_feature(
    name: str,
    spec: Mapping[str, Any],
    config: Config,
    subs: list[Config],
    item: Item,
) -> Config | None:
    """Read one control. Return None if the card does not have it."""
    if spec.get("read") is False:
        return None
    if sub := spec.get("sub"):
        for button in subs:
            if button.get("entity") in (None, item.entity) and all(
                button.get(key) == value
                for key, value in sub.items()
                if key.endswith(("_type", "_attribute")) and key != "sub_button_type"
            ):
                subs.remove(button)
                return {"type": name}
        return None
    value = _get(config, spec["key"]) if "key" in spec else _MISSING
    if "value" in spec:
        if value != spec["value"]:
            return None
        kind = config.get("light_slider_type", "brightness")
        wanted = {"hue": "light-color", "white_temp": "light-color-temp"}
        return {"type": wanted.get(kind, name) if name == "light-brightness" else name}
    if "item" in spec:
        if value is _MISSING or spec["item"] not in as_list(value):
            return None
        options = {
            option: True
            for option, other in spec.get("with", {}).items()
            if other in as_list(value)
        }
        return {"type": name, **options}
    if value is _MISSING or value in ([], None):
        return {"type": name} if spec.get("always") else None
    if spec.get("default") == value:
        return {"type": name}
    if "names" in spec and isinstance(value, list):
        # Several native names can have the same counterpart, take the first one.
        names: dict[str, str] = {}
        for native, target in spec["names"].items():
            names.setdefault(target, native)
        names["on_off"] = "power"
        value = [names[part] for part in value if part in names]
    return {"type": name, spec["option"]: value}


def sub_buttons(config: Config) -> list[Config]:
    """Return all small buttons of a Bubble Card, without their groups."""
    content = config.get("sub_button")
    if isinstance(content, dict):
        content = [*as_list(content.get("main")), *as_list(content.get("bottom"))]
    result: list[Config] = []
    for button in as_list(content):
        if isinstance(button, dict):
            inner = button.get("group")
            result.extend(
                [part for part in as_list(inner) if isinstance(part, dict)]
                if inner is not None
                else [button]
            )
    return result


# Writing


def write(
    item: Item,
    rule: CardRule,
    attributes: Mapping[str, Any],
    icon: str | None = None,
    language: str = "en",
) -> Written:
    """Create a card. Attributes and icon are the current ones of its entity."""
    result = Written({"type": rule.type, **rule.match})
    values = dict(item.values)
    if rule.kind == "template":
        _write_templates(result, values, attributes, language)
        if item.entity:
            values["color"] = color_template(values.get("color"), item.domain)
        if icon and "icon" not in values:
            # Unlike other cards, this one has no icon without being told to.
            values["icon"] = icon
    for name, value in values.items():
        spec = rule.map.get(name)
        if spec is None:
            if name not in ("hide_state", "buttons"):
                _miss(result, name)
        elif isinstance(spec, str):
            _set(result.config, spec, value)
        elif "value" in spec:
            _set(result.config, spec["key"], spec["value"])
        elif spec["kind"] == "name":
            _set(result.config, spec["key"], name_template(value))
        elif not _write_content(result.config, value, spec):
            result.lost.append("content")
    for feature in item.features:
        if rule.native_features:
            result.config.setdefault("features", []).append(feature)
        else:
            _write_feature(result, feature, rule, item, attributes)
    result.config |= item.common
    return result


def _miss(result: Written, name: str) -> None:
    """Remember that a property has no counterpart."""
    (result.changed if name in LOOKS else result.lost).append(name)


def _write_content(config: Config, content: list[str], spec: Mapping[str, Any]) -> bool:
    """Write what is shown below the name. Return False if that is not possible."""
    if spec["kind"] == "list":
        config[spec["key"]] = content[0] if len(content) == 1 else content
        return True
    names = spec["values"]
    if spec.get("any"):
        config[spec["key"]] = [names.get(part, part) for part in content]
        return True
    if len(content) == 1 and content[0] in names:
        config[spec["key"]] = names[content[0]]
        return True
    return False


def _write_feature(
    result: Written,
    feature: Config,
    rule: CardRule,
    item: Item,
    attributes: Mapping[str, Any],
) -> None:
    """Add a control, or remember that it is missing."""
    name = str(feature.get("type"))
    spec = rule.features.get(name) if isinstance(rule.features, Mapping) else None
    config = result.config
    if spec is None:
        result.lost.append(f"feature:{name}")
        return
    handled = {"type"}
    if "sub" in spec:
        buttons = config.setdefault("sub_button", {}).setdefault(spec["place"], [])
        buttons.append({"entity": item.entity, **spec["sub"]})
    elif "value" in spec:
        if spec["key"] in config:
            # The only place for this control is taken.
            result.lost.append(f"feature:{name}")
            return
        config[spec["key"]] = spec["value"]
    elif "item" in spec:
        items = config.setdefault(spec["key"], [])
        extra = [
            other
            for option, other in spec.get("with", {}).items()
            if feature.get(option)
        ]
        items.extend(part for part in (*extra, spec["item"]) if part not in items)
        handled |= set(spec.get("with", ()))
    elif "option" in spec:
        handled.add(spec["option"])
        value = feature.get(spec["option"])
        if value is None:
            value = attributes.get(spec.get("attribute", ""), spec.get("default"))
        if "names" in spec and isinstance(value, list):
            known = [spec["names"].get(part, part) for part in value]
            allowed = set(spec["names"].values())
            result.lost.extend(
                f"feature:{name} ({part})" for part in known if part not in allowed
            )
            value = list(dict.fromkeys(part for part in known if part in allowed))
        if value is not None and not (
            spec.get("always") and value == spec.get("default")
        ):
            config[spec["key"]] = value
    result.changed.extend(f"{name}: {key}" for key in feature if key not in handled)


# Templates

_NAME = "{{ state_attr(entity, 'friendly_name') }}"
_NAME_PARTS = {
    # An entity without a name of its own has the one of its device.
    "entity": "{{ entity_name(entity, fallback=True) }}",
    "device": "{{ device_name(entity) or '' }}",
    "area": "{{ area_name(entity) or '' }}",
    "floor": "{{ floor_name(entity) or '' }}",
}
# The same if the device is a part of the name anyway
_OWN_NAME = "{{ entity_name(entity) }}"
_NAME_TYPES = {
    **{template: kind for kind, template in _NAME_PARTS.items()},
    _OWN_NAME: "entity",
}
_KNOWN_NAMES = re.compile(f"({'|'.join(map(re.escape, _NAME_TYPES))})")
_TIME = "{{{{ relative_time(states[entity].{}) }}}}"
_TIMES = ("last_changed", "last_updated")
_ATTRIBUTE = re.compile(r"\{\{ state_attr\(entity, '(\w+)'\) \}\}")
_UNIT = "unit_of_measurement"
# Templates always return numbers with a point, but cards show them with a comma.
_COMMA = frozenset(
    [
        "bg",
        "bs",
        "ca",
        "cs",
        "da",
        "de",
        "el",
        "es",
        "et",
        "eu",
        "fi",
        "fr",
        "gl",
        "hr",
        "hu",
        "hy",
        "id",
        "is",
        "it",
        "ka",
        "lt",
        "lv",
        "mk",
        "nb",
        "nl",
        "nn",
        "pl",
        "pt",
        "pt-BR",
        "ro",
        "ru",
        "sk",
        "sl",
        "sq",
        "sr",
        "sr-Latn",
        "sv",
        "tr",
        "uk",
        "vi",
    ]
)


def name_template(name: Any) -> str:
    """Return a template with the name the native card would show."""
    if isinstance(name, str):
        return name
    parts = [part for part in as_list(name) if isinstance(part, dict)]
    with_device = any(part.get("type") == "device" for part in parts)
    texts = []
    for part in parts:
        kind = str(part.get("type"))
        if kind == "text":
            texts.append(str(part.get("text", "")))
        elif kind == "entity" and with_device:
            texts.append(_OWN_NAME)
        elif kind in _NAME_PARTS:
            texts.append(_NAME_PARTS[kind])
    return " ".join(texts) or _NAME


def is_translatable(content: Iterable[str], language: str) -> bool:
    """Return True if a template can show it in a language.

    Home Assistant only writes elapsed times in English.
    """
    return language.startswith("en") or not any(part in _TIMES for part in content)


def state_template(entity: str, attributes: Mapping[str, Any], language: str) -> str:
    """Return a template with the state. The entity is a variable or a quoted ID."""
    if _UNIT not in attributes:
        return f"{{{{ state_translated({entity}) }}}}"
    return f"{{{{ states({entity}, with_unit=True){comma_filter(language)} }}}}"


def comma_filter(language: str) -> str:
    """Return the end of a template with a number, in the way a language writes it."""
    return " | replace('.', ',')" if language in _COMMA else ""


def content_template(
    content: Iterable[str], attributes: Mapping[str, Any], language: str
) -> str:
    """Return a template with the state, or with something else."""
    parts = []
    for part in content:
        if part == "state":
            parts.append(state_template("entity", attributes, language))
        elif part in _TIMES:
            parts.append(_TIME.format(part))
        else:
            parts.append(f"{{{{ state_attr(entity, '{part}') }}}}")
    return SEPARATOR.join(parts)


def _write_templates(
    result: Written,
    values: dict[str, Any],
    attributes: Mapping[str, Any],
    language: str,
) -> None:
    """Write name and content as templates."""
    if "primary" in values or "secondary" in values:
        # It was a template before.
        for key in ("primary", "secondary"):
            if (value := values.pop(key, None)) is not None:
                result.config[key] = value
        return
    result.config["primary"] = name_template(values.pop("name", None))
    content = values.pop("content", ["state"])
    if not is_translatable(content, language):
        result.lost.append("content")
        content = [part for part in content if part not in _TIMES] or ["state"]
    if not values.pop("hide_state", False):
        result.config["secondary"] = content_template(content, attributes, language)


def _read_templates(config: Config, item: Item) -> None:
    """Recognize the templates from above. All others stay as they are."""
    primary, secondary = config.get("primary"), config.get("secondary")
    if "entity" not in config and not is_template(primary):
        # A room, or a button which only does something
        if "area" in config:
            item.kind = "area"
        elif not is_template(secondary):
            item.kind = "entity"
        if item.kind != "template":
            item.values |= {
                key: value
                for key, value in (("name", primary), ("text", secondary))
                if value
            }
            return
    content = parse_content(secondary)
    name = parse_name(primary)
    if content is None or name is None or "entity" not in config:
        item.values |= {
            key: value
            for key, value in (("primary", primary), ("secondary", secondary))
            if value
        }
        return
    item.kind = "entity"
    if name:
        item.values["name"] = name
    if not content:
        item.values["hide_state"] = True
    elif content != ["state"]:
        item.values["content"] = content


def parse_name(text: Any) -> Any:
    """Return the name for a template, an empty text for the usual one, or None."""
    if not isinstance(text, str) or not text:
        return None
    if text == _NAME:
        return ""
    if not is_template(text):
        return text
    parts = []
    for part in map(str.strip, _KNOWN_NAMES.split(text)):
        if kind := _NAME_TYPES.get(part):
            parts.append({"type": kind})
        elif is_template(part):
            return None
        elif part:
            parts.append({"type": "text", "text": part})
    return parts[0] if len(parts) == 1 else parts


def parse_content(text: Any) -> list[str] | None:
    """Return what a template shows, or None for an unknown one."""
    if not text:
        return []
    if not isinstance(text, str):
        return None
    known = {
        state_template("entity", attributes, language): "state"
        for attributes in ({}, {_UNIT: ""})
        for language in ("en", "de")
    }
    known |= {_TIME.format(name): name for name in _TIMES}
    result = []
    for part in text.split(SEPARATOR):
        if part in known:
            result.append(known[part])
        elif match := _ATTRIBUTE.fullmatch(part):
            result.append(match[1])
        else:
            return None
    return result


def is_template(content: Any) -> bool:
    """Return True if any text is calculated by Home Assistant or in the browser."""
    if isinstance(content, str):
        return "{{" in content or "{%" in content or "[[[" in content
    if isinstance(content, Mapping):
        return any(is_template(value) for value in content.values())
    if isinstance(content, Sequence):
        return any(is_template(value) for value in content)
    return False
