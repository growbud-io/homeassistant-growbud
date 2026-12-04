from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfElectricCurrent, UnitOfElectricPotential, UnitOfEnergy, UnitOfPower, UnitOfPressure, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from .const import CHANNEL_COUNT, HOLD_OWNER_NAMES, INPUT_KIND_NONE, LINK_RESULT_NAMES, MAP_PLATFORM_SENSOR, is_ble_sensor
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudCalEntity, GrowbudChannelEntity, GrowbudEntity, GrowbudOutletEntity, primary_input_ok
from .extension import EXTENSION
from .maps import mapping_id_of
from .protocol import ControllerSnapshot, DroSnapshot, OutletSnapshot

@dataclass(frozen=True, slots=True)
class ControllerSensorDescription(SensorEntityDescription):
    value: Callable[[ControllerSnapshot], StateType] = lambda snap: None
CONTROLLER_SENSORS: tuple[ControllerSensorDescription, ...] = (ControllerSensorDescription(key='vbus', translation_key='vbus', native_unit_of_measurement=UnitOfElectricPotential.VOLT, device_class=SensorDeviceClass.VOLTAGE, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=3, value=lambda s: round(s.vbus_v, 3)), ControllerSensorDescription(key='board_temperature', translation_key='board_temperature', native_unit_of_measurement=UnitOfTemperature.CELSIUS, device_class=SensorDeviceClass.TEMPERATURE, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1, value=lambda s: round(s.board_temp_c, 1)), ControllerSensorDescription(key='firmware_version', translation_key='firmware_version', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.fw_version_label), ControllerSensorDescription(key='protocol_version', translation_key='protocol_version', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.identity.protocol_version), ControllerSensorDescription(key='mode_configured', translation_key='mode_configured', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.mode_configured_name), ControllerSensorDescription(key='mode_detected', translation_key='mode_detected', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.mode_detected_name), ControllerSensorDescription(key='device_fault', translation_key='device_fault', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.device_fault_name), ControllerSensorDescription(key='input_mv', translation_key='input_mv', native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT, device_class=SensorDeviceClass.VOLTAGE, state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.input_mv if primary_input_ok(s) else None), ControllerSensorDescription(key='input_pulses', translation_key='input_pulses', state_class=SensorStateClass.TOTAL_INCREASING, entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.input_pulses if primary_input_ok(s) else None), ControllerSensorDescription(key='comms_timeout', translation_key='comms_timeout', native_unit_of_measurement=UnitOfTime.MINUTES, entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.comms_timeout_min), ControllerSensorDescription(key='clock_epoch', translation_key='clock_epoch', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.epoch_s if s.clock_valid else None), ControllerSensorDescription(key='schedules_stored', translation_key='schedules_stored', entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.schedules_stored))

def _dro_entities(coordinator: GrowbudCoordinator, sample: DroSnapshot) -> list[SensorEntity]:
    return [DroAirTempSensor(coordinator, sample), DroHumiditySensor(coordinator, sample), DroVpdSensor(coordinator, sample), DroVwcSensor(coordinator, sample), DroPoreEcSensor(coordinator, sample), DroBulkEcSensor(coordinator, sample), DroBatterySensor(coordinator, sample)]

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    if is_ble_sensor(dict(entry.data)):
        from .dro import sensor as dro_sensor
        await dro_sensor.async_setup_entry(hass, entry, async_add_entities)
        return
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [GrowbudSensor(coordinator, description) for description in CONTROLLER_SENSORS]
    for index in range(CHANNEL_COUNT):
        entities.extend([ChannelStateSensor(coordinator, index), ChannelFaultSensor(coordinator, index), ChannelLevelSensor(coordinator, index), ChannelCurrentSensor(coordinator, index), ChannelInputMvSensor(coordinator, index), ChannelPulsesSensor(coordinator, index), ChannelHoldOwnerSensor(coordinator, index)])
    known_serials = {sample.serial for sample in coordinator.data.sensors if sample.occupied}
    for sample in coordinator.data.sensors:
        if sample.occupied:
            entities.extend(_dro_entities(coordinator, sample))
    entities.extend(EXTENSION.entities('sensor', coordinator))
    entities.extend([LinkResultSensor(coordinator), LinkPendingSensor(coordinator)])
    known_outlets = {outlet.address for outlet in coordinator.data.outlets if outlet.occupied}
    for outlet in coordinator.data.outlets:
        if outlet.occupied:
            entities.extend(_outlet_entities(coordinator, outlet))
    for mapping in coordinator.remote_maps:
        if mapping.get('platform') == MAP_PLATFORM_SENSOR:
            entities.append(RemoteMapSensor(coordinator, mapping))
    async_add_entities(entities)

    def _add_new_dro() -> None:
        new: list[SensorEntity] = []
        for sample in coordinator.data.sensors:
            if sample.occupied and sample.serial not in known_serials:
                known_serials.add(sample.serial)
                new.extend(_dro_entities(coordinator, sample))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_dro))

    def _add_new_outlets() -> None:
        new: list[SensorEntity] = []
        for outlet in coordinator.data.outlets:
            if outlet.occupied and outlet.address not in known_outlets:
                known_outlets.add(outlet.address)
                new.extend(_outlet_entities(coordinator, outlet))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_outlets))

class GrowbudSensor(GrowbudEntity, SensorEntity):

    def __init__(self, coordinator: GrowbudCoordinator, description: ControllerSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._value = description.value

    @property
    def native_value(self) -> StateType:
        return self._value(self.snapshot)

    @property
    def available(self) -> bool:
        if self.entity_description.key in ('input_mv', 'input_pulses'):
            return super().available and primary_input_ok(self.snapshot)
        return super().available

class ChannelStateSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_state'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'state')

    @property
    def native_value(self) -> str:
        return self.channel.state_name

class ChannelFaultSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_fault'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'fault')

    @property
    def native_value(self) -> str:
        return self.channel.fault_name

class ChannelLevelSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_level'
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'level')

    @property
    def native_value(self) -> int:
        return self.channel.level_pct

class ChannelCurrentSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_current'
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.MILLIAMPERE
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'current')

    @property
    def native_value(self) -> int | None:
        return self.channel.current_ma

    @property
    def available(self) -> bool:
        return super().available and self.channel.current_ma is not None

class ChannelInputMvSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_input_mv'
    _attr_native_unit_of_measurement = UnitOfElectricPotential.MILLIVOLT
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'input_mv')

    @property
    def native_value(self) -> int | None:
        if not self.available:
            return None
        return self.channel.input_mv

    @property
    def available(self) -> bool:
        ch = self.channel
        return super().available and ch.input_valid and (ch.input_kind != INPUT_KIND_NONE)

class ChannelPulsesSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_pulses'
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'pulses')

    @property
    def native_value(self) -> int | None:
        if not self.available:
            return None
        return self.channel.input_pulses

    @property
    def available(self) -> bool:
        ch = self.channel
        return super().available and ch.input_valid and (ch.input_kind != INPUT_KIND_NONE)

class ChannelHoldOwnerSensor(GrowbudChannelEntity, SensorEntity):
    _attr_translation_key = 'channel_hold_owner'
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'hold_owner')
        self._attr_options = list(HOLD_OWNER_NAMES.values())

    @property
    def native_value(self) -> str | None:
        return self.channel.hold_owner_name

class OutletVoltageSensor(GrowbudOutletEntity, SensorEntity):
    _attr_translation_key = 'outlet_voltage'
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: GrowbudCoordinator, outlet: OutletSnapshot) -> None:
        super().__init__(coordinator, outlet.slot, 'voltage', outlet.address)

    @property
    def native_value(self) -> float | None:
        entry = self.outlet
        return entry.volts if entry is not None else None

class OutletCurrentSensor(GrowbudOutletEntity, SensorEntity):
    _attr_translation_key = 'outlet_current'
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.MILLIAMPERE
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: GrowbudCoordinator, outlet: OutletSnapshot) -> None:
        super().__init__(coordinator, outlet.slot, 'current', outlet.address)

    @property
    def native_value(self) -> int | None:
        entry = self.outlet
        return entry.current_ma if entry is not None else None

class OutletPowerSensor(GrowbudOutletEntity, SensorEntity):
    _attr_translation_key = 'outlet_power'
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: GrowbudCoordinator, outlet: OutletSnapshot) -> None:
        super().__init__(coordinator, outlet.slot, 'power', outlet.address)

    @property
    def native_value(self) -> int | None:
        entry = self.outlet
        return entry.watts if entry is not None else None

class OutletEnergySensor(GrowbudOutletEntity, SensorEntity):
    _attr_translation_key = 'outlet_energy'
    _attr_native_unit_of_measurement = UnitOfEnergy.WATT_HOUR
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator: GrowbudCoordinator, outlet: OutletSnapshot) -> None:
        super().__init__(coordinator, outlet.slot, 'energy', outlet.address)

    @property
    def native_value(self) -> int | None:
        entry = self.outlet
        if entry is None or not entry.energy_valid:
            return None
        return entry.energy_wh

def _outlet_entities(coordinator: GrowbudCoordinator, outlet: OutletSnapshot) -> list[SensorEntity]:
    return [OutletVoltageSensor(coordinator, outlet), OutletCurrentSensor(coordinator, outlet), OutletPowerSensor(coordinator, outlet), OutletEnergySensor(coordinator, outlet)]

class DroAirTempSensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_air_temperature'
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'air_temperature', sample.serial)

    @property
    def native_value(self) -> int | None:
        cal = self.cal
        return None if cal is None else cal.air_temp

class DroHumiditySensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_humidity'
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'humidity', sample.serial)

    @property
    def native_value(self) -> int | None:
        cal = self.cal
        return None if cal is None else cal.humidity_pct

class DroVpdSensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_vpd'
    _attr_device_class = SensorDeviceClass.PRESSURE
    _attr_native_unit_of_measurement = UnitOfPressure.KPA
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'vpd', sample.serial)

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        return None if cal is None else cal.vpd_raw / 100.0

class DroBatterySensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_battery_voltage'
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'battery', sample.serial)

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        return None if cal is None else cal.battery_volts

class DroVwcSensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_vwc'
    _attr_device_class = SensorDeviceClass.MOISTURE
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'vwc', sample.serial)

    @property
    def available(self) -> bool:
        cal = self.cal
        return super().available and cal is not None and cal.calibrated

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        return None if cal is None else cal.vwc_pct

class DroPoreEcSensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_pore_ec'
    _attr_native_unit_of_measurement = 'mS/cm'
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'pore_ec', sample.serial)

    @property
    def available(self) -> bool:
        cal = self.cal
        return super().available and cal is not None and cal.calibrated and cal.pore_ec_available

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        return None if cal is None else cal.pore_ec

class DroBulkEcSensor(GrowbudCalEntity, SensorEntity):
    _attr_translation_key = 'dro_bulk_ec'
    _attr_native_unit_of_measurement = 'mS/cm'
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'bulk_ec', sample.serial)

    @property
    def available(self) -> bool:
        cal = self.cal
        return super().available and cal is not None and cal.calibrated and cal.ec_available

    @property
    def native_value(self) -> float | None:
        cal = self.cal
        return None if cal is None else cal.bulk_ec

class LinkResultSensor(GrowbudEntity, SensorEntity):
    _attr_translation_key = 'link_result'
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = sorted(set(LINK_RESULT_NAMES.values()))

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'link_result')

    @property
    def available(self) -> bool:
        return super().available and self.snapshot.link is not None

    @property
    def native_value(self) -> str | None:
        link = self.snapshot.link
        return None if link is None else link.result_name

class LinkPendingSensor(GrowbudEntity, SensorEntity):
    _attr_translation_key = 'link_pending'
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'link_pending')

    @property
    def available(self) -> bool:
        return super().available and self.snapshot.link is not None

    @property
    def native_value(self) -> int | None:
        link = self.snapshot.link
        return None if link is None else link.pending

class RemoteMapSensor(GrowbudEntity, SensorEntity):
    _attr_translation_key = 'remote_map'

    def __init__(self, coordinator: GrowbudCoordinator, mapping: dict) -> None:
        super().__init__(coordinator, f'rmap_{mapping_id_of(mapping)}')
        self._mapping = mapping
        self._attr_name = mapping.get('name') or mapping_id_of(mapping)
        self._attr_suggested_display_precision = mapping.get('precision')
        unit = mapping.get('unit')
        if unit:
            self._attr_native_unit_of_measurement = unit
        device_class = mapping.get('device_class')
        if device_class:
            try:
                self._attr_device_class = SensorDeviceClass(device_class)
            except ValueError:
                self._attr_device_class = None
        state_class = mapping.get('state_class')
        if state_class:
            try:
                self._attr_state_class = SensorStateClass(state_class)
            except ValueError:
                self._attr_state_class = None

    @property
    def available(self) -> bool:
        value = self.coordinator.map_states.get(mapping_id_of(self._mapping), None)
        return super().available and value is not None

    @property
    def native_value(self):
        return self.coordinator.map_states.get(mapping_id_of(self._mapping))
