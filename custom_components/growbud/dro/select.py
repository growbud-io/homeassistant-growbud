from __future__ import annotations
from typing import ClassVar
from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import SELECT_MEDIUM_IDS
from .coordinator import GrowbudDroConfigEntry
from .sensor import DroEntity, DroSensorDescription

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudDroConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([DroGrowMediumSelect(entry.runtime_data, GROW_MEDIUM_SELECT)])
GROW_MEDIUM_SELECT = DroSensorDescription(key='grow_medium_select', translation_key='grow_medium_select', value=lambda adv: adv.grow_medium)

class DroGrowMediumSelect(DroEntity, SelectEntity):
    _attr_options: ClassVar[list[str]] = list(SELECT_MEDIUM_IDS)

    @property
    def current_option(self) -> str | None:
        advertisement = self.coordinator.data
        if advertisement is None:
            return None
        medium = advertisement.grow_medium
        return medium if medium in SELECT_MEDIUM_IDS else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_medium(option)
