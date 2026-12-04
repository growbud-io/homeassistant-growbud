from __future__ import annotations
import re
from homeassistant.components.text import TextEntity, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudEntity, async_add_supported_entities
from .protocol import sensor_family
_SERIAL_PATTERN = '^$|^[0-9A-Fa-f]{8}$'
_SERIAL_RE = re.compile(_SERIAL_PATTERN)

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_supported_entities(entry, async_add_entities, [LinkSensorText(coordinator)])

class LinkSensorText(GrowbudEntity, TextEntity):
    _attr_translation_key = 'link_sensor'
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = 8
    _attr_pattern = _SERIAL_PATTERN

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'link_sensor')
        self._submitted: str | None = None

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.controller.link_supported

    @property
    def native_value(self) -> str | None:
        return self._submitted

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        link = self.snapshot.link
        return {'result': link.result_name if link is not None else 'unknown', 'awaiting_advertisement': link.pending if link is not None else 0}

    async def async_set_value(self, value: str) -> None:
        text = value.strip()
        if not text:
            if self._submitted is None:
                return
            serial = int(self._submitted, 16)
            await self.coordinator.async_apply(lambda: self.coordinator.controller.async_unlink_sensor(serial))
            self._submitted = None
            self.async_write_ha_state()
            return
        if not _SERIAL_RE.match(text):
            raise ServiceValidationError('A Growbud sensor serial is 8 hex digits, e.g. E2001234')
        serial = int(text, 16)
        if sensor_family(serial) is None:
            raise ServiceValidationError(f'{text.upper()} is not a Dro or Vero serial (those start E2 or E3)')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_link_sensor(serial))
        self._submitted = text.upper()
        self.async_write_ha_state()
