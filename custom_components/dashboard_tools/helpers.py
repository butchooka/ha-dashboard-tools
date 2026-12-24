"""Move an expensive template out of a card."""

from copy import deepcopy
from typing import Any

from jinja2 import Environment, TemplateSyntaxError, nodes

from homeassistant.util import slugify

from .lists import title_of
from .rules import Config
from .walk import Node, Path, get

# Only the card knows these, a sensor does not.
_ONLY_IN_CARDS = {"area", "config", "entity", "hass", "user"}
_MINUTES = 5


def template_helper(
    node: Node, path: Path, template: str, *, is_list: bool
) -> tuple[Config, Config] | None:
    """Return a sensor with the result of a template, and the card which uses it.

    The state of a sensor is short, so the result is an attribute. None if the template
    needs something which only exists in the card.
    """
    if not path or _needs_card(template):
        return None
    name = f"{title_of(node.config) or node.view_title} (Dashboard)"
    sensor = f"sensor.{slugify(name)}"
    # Filter cards also understand a text with commas.
    key = "entities" if is_list or path == ("filter", "template") else "content"
    helper: Config = {
        "template": [
            {
                "triggers": [
                    {"trigger": "time_pattern", "minutes": f"/{_MINUTES}"},
                    {"trigger": "homeassistant", "event": "start"},
                    {"trigger": "event", "event_type": "event_template_reloaded"},
                ],
                "actions": [{"variables": {"found": template}}],
                "sensor": [
                    {
                        "name": name,
                        "unique_id": slugify(name),
                        "state": "{{ found | count }}"
                        if key == "entities"
                        else "{{ now().isoformat() }}",
                        "attributes": {key: "{{ found }}"},
                    }
                ],
            }
        ]
    }
    card = deepcopy(node.config)
    empty = "[]" if key == "entities" else "''"
    get(card, path[:-1])[path[-1]] = (
        f"{{{{ state_attr('{sensor}', '{key}') or {empty} }}}}"
    )
    return helper, card


def _needs_card(template: str) -> bool:
    """Return True if a template uses variables of the card."""
    environment: Any = Environment(
        extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"], autoescape=False
    )
    try:
        names = list(environment.parse(template).find_all(nodes.Name))
    except TemplateSyntaxError:
        return True
    own = {item.name for item in names if item.ctx == "store"}
    return bool({item.name for item in names} & _ONLY_IN_CARDS - own)
