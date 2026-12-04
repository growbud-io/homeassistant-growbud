from __future__ import annotations
from typing import Any
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, async_add_supported_entities, live_is_on

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_supported_entities(entry, async_add_entities, [ChannelFan(coordinator, index) for index in range(CHANNEL_COUNT)])

class ChannelFan(GrowbudChannelEntity, FanEntity):
    _attr_translation_key = 'fan'
    _attr_speed_count = 100

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'fan')

    @property
    def supported_features(self) -> FanEntityFeature:
        features = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if self.channel.can_level:
            features |= FanEntityFeature.SET_SPEED
        return features

    @property
    def available(self) -> bool:
        ch = self.channel
        return super().available and ch.device_type == DeviceType.FAN and (ch.can_onoff or ch.can_level)

    @property
    def is_on(self) -> bool | None:
        return live_is_on(self.channel.state)

    @property
    def percentage(self) -> int | None:
        if not self.channel.can_level:
            return None
        return self.channel.level_pct

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage <= 0:
            await self.async_turn_off()
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_level(self._channel, percentage))

    async def async_turn_on(self, percentage: int | None=None, preset_mode: str | None=None, **kwargs: Any) -> None:
        if percentage is None and (not self.channel.can_onoff):
            percentage = 100
        if percentage is not None and self.channel.can_level:
            await self.async_set_percentage(percentage)
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self.channel.can_onoff:
            await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_level(self._channel, 0))
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, False))
