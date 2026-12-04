from __future__ import annotations
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, MAP_PLATFORM_NUMBER, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, GrowbudDroEntity, GrowbudEntity, async_add_supported_entities, channel_stroke_ms
from .maps import async_write_mapping, mapping_id_of

def _whole_number(value: float) -> int:
    try:
        result = int(value)
    except (ValueError, OverflowError) as err:
        raise HomeAssistantError('Enter a whole number') from err
    if isinstance(value, bool) or result != value:
        raise HomeAssistantError('Enter a whole number')
    return result

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[NumberEntity] = [CommsTimeoutNumber(coordinator)]
    for index in range(CHANNEL_COUNT):
        entities.extend([ChannelLevelNumber(coordinator, index), ChannelStrokeNumber(coordinator, index)])
    entities.extend((SensorReadPeriodNumber(coordinator, sample.slot, sample.serial) for sample in coordinator.data.sensors if sample.occupied))
    maps = [RemoteMapNumber(coordinator, mapping) for mapping in coordinator.remote_maps if mapping.get('platform') == MAP_PLATFORM_NUMBER]
    async_add_supported_entities(entry, async_add_entities, entities)
    if maps:
        async_add_entities(maps)
    known_serials = {sample.serial for sample in coordinator.data.sensors if sample.occupied}

    def _add_new_periods() -> None:
        new: list[NumberEntity] = []
        for sample in coordinator.data.sensors:
            if sample.occupied and sample.serial not in known_serials:
                known_serials.add(sample.serial)
                new.append(SensorReadPeriodNumber(coordinator, sample.slot, sample.serial))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_periods))

class SensorReadPeriodNumber(GrowbudDroEntity, NumberEntity):
    _attr_translation_key = 'sensor_read_period'
    _attr_native_min_value = 10
    _attr_native_max_value = 600
    _attr_native_step = 10
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, slot: int, serial: int) -> None:
        super().__init__(coordinator, slot, 'read_period', serial)

    @property
    def available(self) -> bool:
        return super().available and self.cal is not None and (self.cal.sensor_read_period_s >= 10)

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        if cal is None or cal.sensor_read_period_s < 10:
            return None
        return float(cal.sensor_read_period_s)

    async def async_set_native_value(self, value: float) -> None:
        period = _whole_number(value)
        sample = self.dro
        if sample is None:
            raise HomeAssistantError('That sensor is no longer linked')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_sensor_read_period(sample.slot, period))

class CommsTimeoutNumber(GrowbudEntity, NumberEntity):
    _attr_translation_key = 'comms_timeout'
    _attr_native_min_value = 1
    _attr_native_max_value = 65535
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'comms_timeout_set')

    @property
    def available(self) -> bool:
        return super().available and bool(self.snapshot.identity.supports_comms_loss)

    @property
    def native_value(self) -> float | None:
        minutes = self.snapshot.comms_timeout_min
        if not minutes:
            return None
        return float(minutes)

    async def async_set_native_value(self, value: float) -> None:
        minutes = _whole_number(value)
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_comms_timeout(minutes))

class ChannelLevelNumber(GrowbudChannelEntity, NumberEntity):
    _attr_translation_key = 'level'
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'level_set')

    @property
    def available(self) -> bool:
        return super().available and self.channel.device_type == DeviceType.PUMP and self.channel.can_level

    @property
    def native_value(self) -> float:
        return float(self.channel.level_pct)

    async def async_set_native_value(self, value: float) -> None:
        percent = _whole_number(value)
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_level(self._channel, percent))

class ChannelStrokeNumber(GrowbudChannelEntity, NumberEntity):
    _attr_translation_key = 'stroke'
    _attr_native_min_value = 0
    _attr_native_max_value = 1000
    _attr_native_step = 10
    _attr_native_unit_of_measurement = UnitOfTime.MILLISECONDS
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'stroke')

    @property
    def available(self) -> bool:
        return super().available and self.channel.device_type == DeviceType.DC_PULSE_VALVE

    @property
    def native_value(self) -> float | None:
        ms = channel_stroke_ms(self.channel)
        if ms is None:
            return None
        return float(ms)

    async def async_set_native_value(self, value: float) -> None:
        ms = _whole_number(value)
        if ms != 0 and (ms < 50 or ms > 1000 or ms % 10 != 0):
            raise HomeAssistantError('Stroke must be 0 (firmware default) or 50-1000 ms in 10 ms steps')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_stroke_ms(self._channel, ms))

class RemoteMapNumber(GrowbudEntity, NumberEntity):
    _attr_translation_key = 'remote_map'
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: GrowbudCoordinator, mapping: dict) -> None:
        super().__init__(coordinator, f'rmap_{mapping_id_of(mapping)}')
        self._mapping = mapping
        self._attr_name = mapping.get('name') or mapping_id_of(mapping)
        self._attr_native_min_value = float(mapping.get('min') or 0)
        self._attr_native_max_value = float(65535 if mapping.get('max') is None else mapping['max'])
        self._attr_native_step = float(mapping.get('step') or 1)

    @property
    def available(self) -> bool:
        value = self.coordinator.map_states.get(mapping_id_of(self._mapping), None)
        return super().available and value is not None

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.map_states.get(mapping_id_of(self._mapping))
        if value is None:
            return None
        return float(value)

    async def async_set_native_value(self, value: float) -> None:
        mapping_id = mapping_id_of(self._mapping)
        number = _whole_number(value)
        try:
            readback = await async_write_mapping(self.coordinator, self._mapping, number)
        except HomeAssistantError:
            self.coordinator.map_states[mapping_id] = None
            self.async_write_ha_state()
            raise
        self.coordinator.map_states[mapping_id] = readback
        self.async_write_ha_state()
