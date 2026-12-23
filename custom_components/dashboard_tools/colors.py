"""Colors for cards which do not know if their entity is active.

A native tile is gray while its entity is turned off, and some other cards do the same.
The ones with templates always have the same color, unless the template looks at the state.
"""

import re
from typing import Any

# Cards of Mushroom use this one if there is no other color.
_USUAL = "blue"
_INACTIVE = {
    "alarm_control_panel": ("disarmed",),
    "camera": ("idle",),
    "cover": ("closed",),
    "device_tracker": ("not_home",),
    "lawn_mower": ("docked", "idle", "paused"),
    "lock": ("locked",),
    "media_player": ("standby",),
    "person": ("not_home",),
    "plant": ("ok",),
    "timer": ("idle", "paused"),
    "vacuum": ("docked", "idle", "paused"),
    "valve": ("closed",),
}
# The state of these is the time when they were used, or unknown.
_ALWAYS_ACTIVE = {
    "ai_task",
    "button",
    "conversation",
    "datetime",
    "event",
    "image",
    "infrared",
    "input_button",
    "notify",
    "radio_frequency",
    "scene",
    "stt",
    "tag",
    "tts",
    "wake_word",
}
_PLAIN = re.compile(r"#?[\w-]+")
_TEMPLATE = re.compile(r"\{\{ '(#?[\w-]+)' if states\(entity\) not in \([^)]*\) \}\}")


def color_template(color: Any, domain: str) -> Any:
    """Return a color which disappears while an entity is not active."""
    if color == _USUAL:
        # Somebody has chosen it, and this has to be different from no color at all.
        return color
    color = color or _USUAL
    if not isinstance(color, str) or not _PLAIN.fullmatch(color):
        return color
    states = ["unavailable"]
    if domain not in _ALWAYS_ACTIVE:
        states += ["unknown", "off", *_INACTIVE.get(domain, ())]
    names = ", ".join(f"'{state}'" for state in states)
    if len(states) == 1:
        names += ","
    return f"{{{{ '{color}' if states(entity) not in ({names}) }}}}"


def plain_color(color: Any) -> Any:
    """Return the color inside of a template from above, None for the usual one."""
    if not isinstance(color, str) or not (found := _TEMPLATE.fullmatch(color)):
        return color
    return found[1] if found[1] != _USUAL else None
