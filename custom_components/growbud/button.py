from __future__ import annotations
from datetime import UTC, datetime
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, DEFAULT_PULSE_MS, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, GrowbudDroEntity, GrowbudEntity, async_add_supported_entities
from .protocol import DroSnapshot

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [SetClockButton(coordinator), IdentifyButton(coordinator)]
    for index in range(CHANNEL_COUNT):
        entities.append(PulseOpenButton(coordinator, index))
        entities.append(PulseCloseButton(coordinator, index))
    known_serials = {sample.serial for sample in coordinator.data.sensors if sample.occupied}
    entities.extend((UnlinkSensorButton(coordinator, sample) for sample in coordinator.data.sensors if sample.occupied))
    async_add_supported_entities(entry, async_add_entities, entities)

    def _add_new_unlink() -> None:
        new: list[ButtonEntity] = []
        for sample in coordinator.data.sensors:
            if sample.occupied and sample.serial not in known_serials:
                known_serials.add(sample.serial)
                new.append(UnlinkSensorButton(coordinator, sample))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_unlink))

class SetClockButton(GrowbudEntity, ButtonEntity):
    _attr_translation_key = 'set_clock'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'set_clock')

    @property
    def available(self) -> bool:
        return super().available and bool(self.snapshot.identity.supports_clock)

    async def async_press(self) -> None:
        epoch = int(datetime.now(tz=UTC).timestamp())
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_clock(epoch))

class IdentifyButton(GrowbudEntity, ButtonEntity):
    _attr_translation_key = 'identify'
    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'identify')

    @property
    def available(self) -> bool:
        return super().available and bool(self.snapshot.identity.supports_identify)

    async def async_press(self) -> None:
        await self.coordinator.controller.async_blink_identify()

class PulseOpenButton(GrowbudChannelEntity, ButtonEntity):
    _attr_translation_key = 'pulse_open'

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'pulse_open')

    @property
    def available(self) -> bool:
        ch = self.channel
        if not super().available or not ch.can_pulse:
            return False
        return ch.device_type in (DeviceType.SOLENOID_VALVE, DeviceType.RELAY)

    async def async_press(self) -> None:
        duration = DEFAULT_PULSE_MS
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_pulse(self._channel, close=False, duration_ms=duration))

class PulseCloseButton(GrowbudChannelEntity, ButtonEntity):
    _attr_translation_key = 'pulse_close'

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'pulse_close')

    @property
    def available(self) -> bool:
        ch = self.channel
        if not super().available or not ch.can_pulse:
            return False
        return ch.device_type in (DeviceType.SOLENOID_VALVE, DeviceType.RELAY)

    async def async_press(self) -> None:
        duration = DEFAULT_PULSE_MS
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_pulse(self._channel, close=True, duration_ms=duration))

class UnlinkSensorButton(GrowbudDroEntity, ButtonEntity):
    _attr_translation_key = 'unlink_sensor'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'unlink', sample.serial)

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.dro is not None and self.coordinator.controller.link_supported

    async def async_press(self) -> None:
        serial = self._dro_serial
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_unlink_sensor(serial))
