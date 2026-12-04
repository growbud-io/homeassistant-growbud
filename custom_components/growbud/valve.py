from __future__ import annotations
from typing import Any
from homeassistant.components.valve import ValveDeviceClass, ValveEntity, ValveEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, async_add_supported_entities, live_is_closed

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_supported_entities(entry, async_add_entities, [ChannelValve(coordinator, index) for index in range(CHANNEL_COUNT)])

class ChannelValve(GrowbudChannelEntity, ValveEntity):
    _attr_translation_key = 'valve'
    _attr_device_class = ValveDeviceClass.WATER
    _attr_reports_position = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'valve')

    @property
    def available(self) -> bool:
        ch = self.channel
        if not super().available:
            return False
        if ch.device_type == DeviceType.DC_PULSE_VALVE:
            return ch.can_onoff or ch.can_pulse
        if ch.device_type == DeviceType.SOLENOID_VALVE:
            return ch.can_onoff
        return False

    @property
    def is_closed(self) -> bool | None:
        return live_is_closed(self.channel.state)

    async def async_open_valve(self, **kwargs: Any) -> None:
        await self._async_set_open(True)

    async def async_close_valve(self, **kwargs: Any) -> None:
        await self._async_set_open(False)

    async def _async_set_open(self, opened: bool) -> None:
        if not self.channel.can_onoff:
            await self.coordinator.async_apply(lambda: self.coordinator.controller.async_pulse(self._channel, close=not opened, duration_ms=0))
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, opened))
