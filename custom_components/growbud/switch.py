from __future__ import annotations
from typing import Any
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, MAP_PLATFORM_SWITCH, DeviceType
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, GrowbudDroEntity, GrowbudEntity, GrowbudOutletEntity, async_add_supported_entities, live_is_on
from .maps import async_write_mapping, mapping_id_of

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[SwitchEntity] = []
    for index in range(CHANNEL_COUNT):
        entities.append(ChannelOutputSwitch(coordinator, index))
        entities.append(ChannelDcContinuousSwitch(coordinator, index))
    maps = [RemoteMapSwitch(coordinator, mapping) for mapping in coordinator.remote_maps if mapping.get('platform') == MAP_PLATFORM_SWITCH]
    outlets = [OutletSwitch(coordinator, outlet.slot, outlet.address) for outlet in coordinator.data.outlets if outlet.occupied]
    entities.extend((SensorVwcEarlyReadSwitch(coordinator, sample.slot, sample.serial) for sample in coordinator.data.sensors if sample.occupied))
    async_add_supported_entities(entry, async_add_entities, entities)
    if maps:
        async_add_entities(maps)
    if outlets:
        async_add_entities(outlets)
    known_serials = {sample.serial for sample in coordinator.data.sensors if sample.occupied}

    def _add_new_vwc_controls() -> None:
        new: list[SwitchEntity] = []
        for sample in coordinator.data.sensors:
            if sample.occupied and sample.serial not in known_serials:
                known_serials.add(sample.serial)
                new.append(SensorVwcEarlyReadSwitch(coordinator, sample.slot, sample.serial))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_vwc_controls))

class SensorVwcEarlyReadSwitch(GrowbudDroEntity, SwitchEntity):
    _attr_translation_key = 'sensor_vwc_early_read'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, slot: int, serial: int) -> None:
        super().__init__(coordinator, slot, 'vwc_early_read', serial)

    @property
    def available(self) -> bool:
        return super().available and self.cal is not None and (self.cal.sensor_read_period_s >= 10)

    @property
    def is_on(self) -> bool | None:
        cal = self.cal
        return None if cal is None else cal.vwc_early_read

    async def _set(self, enabled: bool) -> None:
        sample = self.dro
        if sample is None:
            raise HomeAssistantError('That sensor is no longer linked')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_sensor_vwc_early_read(sample.slot, enabled))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

class OutletSwitch(GrowbudOutletEntity, SwitchEntity):
    _attr_translation_key = 'outlet'
    _attr_device_class = SwitchDeviceClass.OUTLET
    _attr_name = None

    def __init__(self, coordinator: GrowbudCoordinator, slot: int, address: str) -> None:
        super().__init__(coordinator, slot, 'switch', address)

    @property
    def is_on(self) -> bool | None:
        entry = self.outlet
        return entry.output_on if entry is not None else None

    async def _async_switch(self, on: bool) -> None:
        entry = self.outlet
        if entry is None:
            raise HomeAssistantError('That outlet is no longer linked')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_switch_outlet(entry.slot, on))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_switch(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_switch(False)

class ChannelOutputSwitch(GrowbudChannelEntity, SwitchEntity):
    _attr_translation_key = 'output'
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'switch')

    @property
    def available(self) -> bool:
        ch = self.channel
        return super().available and ch.device_type in (DeviceType.RELAY, DeviceType.PUMP) and ch.can_onoff

    @property
    def is_on(self) -> bool | None:
        return live_is_on(self.channel.state)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_on(self._channel, False))
_DC_HOLD_HAZARD = 'Turn this on only for a load that is made to stay powered. A pulse solenoid or a latching solenoid is damaged if it is held energised.'

class ChannelDcContinuousSwitch(GrowbudChannelEntity, SwitchEntity):
    _attr_translation_key = 'dc_continuous'
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'dc_continuous')

    @property
    def available(self) -> bool:
        return super().available and bool(self.snapshot.identity.supports_dc_continuous)

    @property
    def is_on(self) -> bool:
        return self.channel.dc_continuous

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {'hazard': _DC_HOLD_HAZARD}

    async def _set(self, allowed: bool) -> None:
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_dc_continuous(self._channel, allowed))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

class RemoteMapSwitch(GrowbudEntity, SwitchEntity):
    _attr_translation_key = 'remote_map'
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, coordinator: GrowbudCoordinator, mapping: dict) -> None:
        super().__init__(coordinator, f'rmap_{mapping_id_of(mapping)}')
        self._mapping = mapping
        self._attr_name = mapping.get('name') or mapping_id_of(mapping)

    @property
    def available(self) -> bool:
        value = self.coordinator.map_states.get(mapping_id_of(self._mapping), None)
        return super().available and value is not None

    @property
    def is_on(self) -> bool | None:
        value = self.coordinator.map_states.get(mapping_id_of(self._mapping))
        if value is None:
            return None
        on_value = self._mapping.get('state_on', 1)
        off_value = self._mapping.get('state_off', 0)
        if value is True or value == on_value:
            return True
        if value is False or value == off_value:
            return False
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_command(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_command(False)

    async def _async_command(self, on: bool) -> None:
        mapping_id = mapping_id_of(self._mapping)
        on_value = self._mapping.get('state_on', 1)
        off_value = self._mapping.get('state_off', 0)
        try:
            readback = await async_write_mapping(self.coordinator, self._mapping, on_value if on else off_value)
        except HomeAssistantError:
            self.coordinator.map_states[mapping_id] = None
            self.async_write_ha_state()
            raise
        self.coordinator.map_states[mapping_id] = readback
        self.async_write_ha_state()
