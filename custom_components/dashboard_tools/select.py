"""Answers of the user, one entity for each decision."""

from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ProjectEntity
from .project import Project, SavedDecision, ToolsConfigEntry

# Every change writes a dashboard.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ToolsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the decisions of all projects."""
    for key, project in entry.runtime_data.projects.items():
        async_add_entities(
            (
                DecisionSelect(project, number, decision)
                for number, decision in enumerate(project.saved.decisions, 1)
            ),
            config_subentry_id=key,
        )


class DecisionSelect(ProjectEntity, SelectEntity):
    """Choose between the options A, B, and C."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "decision"

    def __init__(self, project: Project, number: int, decision: SavedDecision) -> None:
        """Initialize."""
        super().__init__(project, decision.key)
        self._decision = decision
        self._attr_options = decision.letters
        self._attr_translation_placeholders = {
            "number": str(number),
            "title": decision.title,
        }

    @property
    @override
    def current_option(self) -> str:
        """Return the answer."""
        return self._project.answer(self._decision)

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the answer, the new dashboard follows immediately."""
        await self._project.async_choose(self._decision.key, option)
