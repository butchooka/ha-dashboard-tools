"""Badges, chips, and other small buttons in a form which every family understands."""

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .colors import color_template
from .neutral import (
    Item,
    Written,
    as_list,
    content_template,
    is_template,
    is_translatable,
    name_template,
    parse_content,
    parse_name,
    read,
    read_name,
    with_entity,
)
from .rules import Config, Rules
from .snapshot import Snapshot

MORE_INFO = {"action": "more-info"}
NOTHING = {"action": "none"}

_ACTIONS = (
    ("tap", "tap_action"),
    ("hold", "hold_action"),
    ("double_tap", "double_tap_action"),
)
_VALUES = (
    ("entity", "entity"),
    ("name", "name"),
    ("icon", "icon"),
    ("color", "color"),
    ("color", "icon_color"),
    *_ACTIONS,
)
# Keys which are handled separately
_KNOWN = {
    *(key for _, key in _VALUES),
    *("type", "text", "label", "content", "state_content", "content_info"),
    *("show_name", "show_state", "show_icon", "show_attribute", "attribute"),
    *("show_last_changed", "show_last_updated", "visibility", "entity_id"),
    *("show_temperature", "show_conditions", "sub_button_type", "select_attribute"),
}
# Without these, only the look is different.
_LOOKS = {
    *("picture", "use_entity_picture", "use_light_color", "force_icon", "width"),
    *("show_background", "state_background", "light_background", "fill_width"),
    *("custom_height", "content_layout", "css_class", "scrolling_effect"),
    *("show_arrow", "hide_when_parent_unavailable", "always_visible"),
}
# These chips only work together with the header of Mushroom.
_SPECIAL_CHIPS = ("back", "menu", "quickbar")
_TIMES = {"last_changed": "last-changed", "last_updated": "last-updated"}
# Tapping one of these switches something, so its color is worth showing.
_SWITCHES = {"fan", "input_boolean", "light", "switch"}


# Reading


def read_heading_badge(config: Config) -> Item:
    """Read a badge of a native heading."""
    item = _read(config)
    if config.get("type") == "button":
        _set_text(item, config.get("text") or config.get("label"))
    elif config.get("type", "entity") != "entity":
        item.dropped.append(f"badge: {config['type']}")
    if config.get("show_state") is False:
        item.values["hide_state"] = True
    if config.get("show_icon") is False:
        item.values["hide_icon"] = True
    _set_content(item, as_list(config.get("state_content")))
    item.values.setdefault("tap", NOTHING)
    return item


def read_chip(config: Config) -> Item:
    """Read a chip of Mushroom."""
    kind = config.get("type")
    if kind == "conditional":
        item = read_chip(config.get("chip") or {})
        item.common["visibility"] = [
            _condition(condition) for condition in as_list(config.get("conditions"))
        ]
        return item
    item = _read(config)
    if kind in _SPECIAL_CHIPS:
        item.values["special"] = f"chip: {kind}"
    elif kind == "weather":
        shown = (("show_conditions", "state"), ("show_temperature", "temperature"))
        _set_content(item, [part for key, part in shown if config.get(key)])
        if "content" not in item.values and not config.get("show_conditions"):
            item.values["hide_state"] = True
    elif kind in ("template", "action"):
        text = config.get("content")
        content = parse_content(text) if item.entity else None
        if content:
            _set_content(item, content)
        else:
            _set_text(item, text)
    elif (info := config.get("content_info")) == "none":
        item.values["hide_state"] = True
    elif info:
        _set_content(item, [str(info)])
    item.values.setdefault("tap", MORE_INFO if item.entity else NOTHING)
    return item


def read_sub_button(config: Config) -> Item:
    """Read a small button of a Bubble Card."""
    item = _read(config)
    if name := item.values.pop("name", None):
        read_name(name, item)
    kind = config.get("sub_button_type", "default")
    if kind != "default":
        item.values["special"] = str(config.get("select_attribute") or kind)
    content = as_list(config.get("state_content"))
    if not content:
        # Older versions had a key for each of them.
        content = [
            part
            for key, part in (
                ("show_state", "state"),
                ("show_attribute", str(config.get("attribute", ""))),
                ("show_last_changed", "last_changed"),
                ("show_last_updated", "last_updated"),
            )
            if config.get(key) and part
        ]
    if content:
        _set_content(item, content)
    elif item.entity:
        item.values["hide_state"] = True
    if config.get("show_name"):
        item.values["show_name"] = True
    if config.get("show_icon") is False:
        item.values["hide_icon"] = True
    item.values.setdefault("tap", MORE_INFO if item.entity else NOTHING)
    return item


def read_view_badge(config: Config, rules: Rules) -> Item | None:
    """Read a badge of a view, or return None for one with a special purpose."""
    rule = rules.badge(config)
    if rule is None or rule.kind != "badge":
        return None
    item = read({"type": "entity", **config}, rule, rules)
    if rule.family == "native":
        item.values.setdefault("tap", MORE_INFO)
        return item
    content, label = config.get("content"), config.get("label")
    parsed = parse_content(content) if item.entity else None
    if parsed is None or not content:
        # Only a name, or something which only a template can show
        _set_text(item, content)
    else:
        _set_content(item, parsed)
    if label:
        item.values["show_name"] = True
        name = parse_name(label)
        if name is None:
            item.values["name"] = label
        elif name:
            item.values["name"] = name
    item.unknown = [key for key in item.unknown if key not in ("content", "label")]
    item.values.setdefault("tap", NOTHING)
    return item


def _read(config: Config) -> Item:
    """Read what all of them have in common."""
    item = Item("badge")
    for name, key in _VALUES:
        if config.get(key):
            item.values[name] = config[key]
    if visibility := config.get("visibility"):
        item.common["visibility"] = with_entity(visibility, item.entity)
    for key in config:
        if key in _LOOKS:
            item.dropped.append(key)
        elif key not in _KNOWN:
            item.unknown.append(key)
    return item


def _set_text(item: Item, text: Any) -> None:
    """Show a text instead of a state."""
    item.values["hide_state"] = True
    if text:
        item.values |= {"name": text, "show_name": True}


def _set_content(item: Item, content: Iterable[Any]) -> None:
    """Set what is shown, the name counts separately."""
    names = {hyphen: name for name, hyphen in _TIMES.items()}
    parts = [names.get(str(part), str(part)) for part in content]
    if "name" in parts:
        item.values["show_name"] = True
        parts = [part for part in parts if part != "name"]
        if not parts:
            item.values["hide_state"] = True
    if parts and parts != ["state"]:
        item.values["content"] = parts


def _condition(condition: Any) -> Any:
    """Return a condition of an old chip in the usual form."""
    if not isinstance(condition, dict) or "condition" in condition:
        return condition
    return {"condition": "state", **condition}


# Writing


def write_heading_badge(item: Item, snapshot: Snapshot) -> Written:
    """Create a badge for a native heading."""
    values = item.values
    result = _written(item, templates=False)
    if not item.entity:
        result.config = {
            "type": "button",
            "text": values.get("name"),
            "icon": values.get("icon"),
            "color": values.get("color"),
        }
        return _finish(result, item, NOTHING)
    content = values.get("content")
    if values.get("show_name"):
        # The name is one of the contents.
        state = [] if values.get("hide_state") else content or ["state"]
        content = ["name", *state]
    result.config = {
        "type": "entity",
        "entity": item.entity,
        "name": values.get("name"),
        "icon": values.get("icon"),
        "color": values.get("color"),
        "show_state": False
        if values.get("hide_state") and not values.get("show_name")
        else None,
        "show_icon": False if values.get("hide_icon") else None,
        "state_content": _short(content),
    }
    return _finish(result, item, NOTHING)


def write_native_badge(item: Item, snapshot: Snapshot) -> Written:
    """Create a badge for a native view."""
    values = item.values
    result = _written(item, templates=False)
    if not item.entity:
        result.config = {
            "type": "shortcut",
            "text": values.get("name"),
            "icon": values.get("icon"),
            "color": values.get("color"),
        }
        return _finish(result, item, NOTHING)
    result.config = {
        "type": "entity",
        "entity": item.entity,
        "name": values.get("name"),
        "icon": values.get("icon"),
        "color": values.get("color"),
        "show_name": True if values.get("show_name") else None,
        "show_state": False if values.get("hide_state") else None,
        "show_icon": False if values.get("hide_icon") else None,
        "state_content": _short(values.get("content")),
    }
    return _finish(result, item, MORE_INFO)


def write_template_badge(item: Item, snapshot: Snapshot) -> Written:
    """Create a badge of Mushroom for a view."""
    values = item.values
    result = _written(item, templates=True)
    content = values.get("content", ["state"])
    attributes = snapshot.attributes(item.entity)
    state = None
    if not values.get("hide_state"):
        if not is_translatable(content, snapshot.language):
            result.lost.append("content")
        state = content_template(content, attributes, snapshot.language)
    name = name_template(values.get("name")) if values.get("show_name") else None
    icon = values.get("icon") or snapshot.icon(item.entity)
    result.config = {
        "type": "custom:mushroom-template-badge",
        "entity": item.entity or None,
        "icon": None if values.get("hide_icon") else icon,
        "color": color_template(values.get("color"), item.domain)
        if item.entity
        else values.get("color"),
        "content": state or name,
        "label": name if state else None,
    }
    return _finish(result, item, NOTHING)


def write_chip(item: Item, snapshot: Snapshot) -> Written:
    """Create a chip of Mushroom."""
    values = item.values
    result = _written(item, templates=True)
    if not item.entity or is_template(values.get("name")):
        result.config = {
            "type": "template",
            "entity": item.entity or None,
            "content": values.get("name") if values.get("show_name") else None,
            "icon": values.get("icon") or snapshot.icon(item.entity),
            "icon_color": values.get("color"),
        }
    else:
        info = None
        content = values.get("content", ["state"])
        if values.get("hide_state"):
            info = "name" if values.get("show_name") else "none"
        elif content != ["state"]:
            info = _TIMES.get(content[0])
            if len(content) > 1 or info is None:
                result.lost.append("content")
        if values.get("hide_icon"):
            result.changed.append("icon")
        result.config = {
            "type": "entity",
            "entity": item.entity,
            "name": values.get("name"),
            "icon": values.get("icon"),
            "icon_color": values.get("color"),
            "content_info": info,
        }
    conditions = item.common.get("visibility")
    _finish(result, item, MORE_INFO if item.entity else NOTHING, common=False)
    if conditions:
        chip = result.config
        result.config = {
            "type": "conditional",
            "conditions": conditions,
            "chip": chip,
        }
    return result


def write_sub_button(item: Item, snapshot: Snapshot) -> Written:
    """Create a small button of a Bubble Card."""
    values = item.values
    result = _written(item, templates=True)
    if values.get("color"):
        result.changed.append("color")
    content = None
    if item.entity and not values.get("hide_state"):
        content = [_TIMES.get(part, part) for part in values.get("content", ["state"])]
    name = values.get("name")
    named = values.get("show_name") or (name and not item.entity)
    result.config = {
        "entity": item.entity or None,
        "name": name_template(name) if name else None,
        "icon": values.get("icon"),
        "show_name": True if named else None,
        "show_icon": False if values.get("hide_icon") else None,
        "state_content": content,
        # Otherwise every sensor would look as if it was turned on.
        "state_background": None if item.domain in _SWITCHES else False,
    }
    return _finish(result, item, MORE_INFO if item.entity else NOTHING)


def _written(item: Item, *, templates: bool) -> Written:
    """Return an empty result with everything that no family can take over."""
    result = Written({})
    if special := item.values.get("special"):
        result.lost.append(str(special))
    if item.values.get("picture"):
        result.changed.append("picture")
    if not templates and any(
        is_template(item.values.get(name)) for name in ("name", "icon", "color")
    ):
        result.lost.append("template")
    return result


def _finish(
    result: Written,
    item: Item,
    usual: Mapping[str, str],
    *,
    common: bool = True,
) -> Written:
    """Add actions which are different from the usual one, and remove empty keys."""
    config = result.config
    for name, key in _ACTIONS:
        action = item.values.get(name)
        if action and not (name == "tap" and action == usual):
            config[key] = action
    if common:
        config |= item.common
    result.config = {key: value for key, value in config.items() if value is not None}
    return result


def _short(content: list[str] | None) -> str | list[str] | None:
    """Return a single content without a list around it."""
    return content[0] if content and len(content) == 1 else content


READ: dict[str, Callable[[Config], Item]] = {
    "native": read_heading_badge,
    "mushroom": read_chip,
    "bubble": read_sub_button,
}
WRITE: dict[str, Callable[[Item, Snapshot], Written]] = {
    "native": write_heading_badge,
    "mushroom": write_chip,
    "bubble": write_sub_button,
}
WRITE_VIEW_BADGE: dict[str, Callable[[Item, Snapshot], Written]] = {
    "native": write_native_badge,
    "mushroom": write_template_badge,
    "bubble": write_sub_button,
}
