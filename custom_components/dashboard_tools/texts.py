"""Texts for dialogs and dashboards, in the language of Home Assistant."""

from collections.abc import Mapping
from typing import Self

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN


class Texts:
    """Translated texts, they are stored like the options of a selector."""

    def __init__(
        self, selectors: Mapping[str, str], names: Mapping[str, str] | None = None
    ) -> None:
        """Initialize. The names belong to the IDs of entities and areas."""
        self._selectors = selectors
        self._names = names or {}

    @classmethod
    async def async_create(cls, hass: HomeAssistant) -> Self:
        """Load the texts."""
        texts = await async_get_translations(
            hass, hass.config.language, "selector", {DOMAIN}
        )
        names = {state.entity_id: state.name for state in hass.states.async_all()}
        names |= {area.id: area.name for area in ar.async_get(hass).async_list_areas()}
        return cls(texts, names)

    def name(self, key: str) -> str:
        """Return the name of an entity or an area, or the text itself."""
        return self._names.get(key, key)

    def find(self, selector: str, key: str, /, **placeholders: str) -> str | None:
        """Return a text, or None if there is none."""
        path = f"component.{DOMAIN}.selector.{selector}.options.{key}"
        text = self._selectors.get(path)
        if text is None:
            return None
        for name, value in placeholders.items():
            text = text.replace(f"[{name}]", value)
        return text

    def option(self, selector: str, key: str, /, **placeholders: str) -> str:
        """Return a text, or its key if there is none."""
        return self.find(selector, key, **placeholders) or key

    def missing(self, key: str) -> str:
        """Return the name of something which gets lost."""
        if key.startswith("feature:"):
            return f"`{key.removeprefix('feature:')}`"
        return self.find("missing", key) or f"`{key}`"
