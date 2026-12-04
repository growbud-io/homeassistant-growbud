from __future__ import annotations
from typing import Any
from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.color import brightness_to_value, value_to_brightness
from .const import CHANNEL_COUNT, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, async_add_supported_entities, live_is_on
_LEVEL_RANGE = (1, 100)

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_supported_entities(entry, async_add_entities, [ChannelLight(coordinator, index) for index in range(CHANNEL_COUNT)])

class ChannelLight(GrowbudChannelEntity, LightEntity):
    _attr_translation_key = 'light'

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'light')

    @property
    def available(self) -> bool:
        ch = self.channel
        return super().available and ch.device_type == DeviceType.LIGHT and (ch.can_onoff or ch.can_level)

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        if self.channel.can_level:
            return {ColorMode.BRIGHTNESS}
        return {ColorMode.ONOFF}

    @property
    def color_mode(self) -> ColorMode:
        if self.channel.can_level:
            return ColorMode.BRIGHTNESS
        return ColorMode.ONOFF

    @property
    def is_on(self) -> bool | None:
        return live_is_on(self.channel.state)

    @property
    def brightness(self) -> int | None:
        if not self.channel.can_level:
            return None
        level = self.channel.level_pct
        if level <= 0:
            return 0
        return value_to_brightness(_LEVEL_RANGE, level)

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self.channel.can_onoff and ATTR_BRIGHTNESS not in kwargs:
            kwargs[ATTR_BRIGHTNESS] = 255
        if ATTR_BRIGHTNESS in kwargs and self.channel.can_level:
            percent = max(1, round(brightness_to_value(_LEVEL_RANGE, kwargs[ATTR_BRIGHTNESS])))
            await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_level(self._channel, percent))
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self.channel.can_onoff:
            await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_level(self._channel, 0))
            return
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, False))
