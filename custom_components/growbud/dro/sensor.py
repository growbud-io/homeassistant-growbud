from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfConductivity, UnitOfElectricPotential, UnitOfPressure, UnitOfTemperature
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .advertisement import DroAdvertisement
from .const import DOMAIN, MANUFACTURER
from .coordinator import DroBleCoordinator, GrowbudDroConfigEntry

@dataclass(frozen=True, kw_only=True)
class DroSensorDescription(SensorEntityDescription):
    value: Callable[[DroAdvertisement], float | int | None]
SENSORS: tuple[DroSensorDescription, ...] = (DroSensorDescription(key='air_temperature', translation_key='air_temperature', device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT, state_class=SensorStateClass.MEASUREMENT, value=lambda adv: adv.air_temp), DroSensorDescription(key='humidity', translation_key='humidity', device_class=SensorDeviceClass.HUMIDITY, native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT, value=lambda adv: adv.humidity), DroSensorDescription(key='vpd', translation_key='vpd', native_unit_of_measurement=UnitOfPressure.KPA, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=2, value=lambda adv: adv.vpd_kpa), DroSensorDescription(key='vwc', translation_key='vwc', device_class=SensorDeviceClass.MOISTURE, native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1, value=lambda adv: adv.vwc_pct), DroSensorDescription(key='pore_ec', translation_key='pore_ec', device_class=SensorDeviceClass.CONDUCTIVITY, native_unit_of_measurement=UnitOfConductivity.MILLISIEMENS_PER_CM, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=2, value=lambda adv: adv.pore_ec), DroSensorDescription(key='bulk_ec', translation_key='bulk_ec', device_class=SensorDeviceClass.CONDUCTIVITY, native_unit_of_measurement=UnitOfConductivity.MILLISIEMENS_PER_CM, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=2, value=lambda adv: adv.bulk_ec), DroSensorDescription(key='battery', translation_key='battery_voltage', device_class=SensorDeviceClass.VOLTAGE, native_unit_of_measurement=UnitOfElectricPotential.VOLT, state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1, entity_category=EntityCategory.DIAGNOSTIC, value=lambda adv: adv.battery_volts))
GROW_MEDIUM = DroSensorDescription(key='grow_medium', translation_key='grow_medium', device_class=SensorDeviceClass.ENUM, options=['promix', 'coco', 'rockwool', 'mineral', 'unconfigured'], entity_category=EntityCategory.DIAGNOSTIC, value=lambda adv: adv.grow_medium or 'unconfigured')
CALIBRATION = DroSensorDescription(key='calibration', translation_key='calibration', device_class=SensorDeviceClass.ENUM, options=['loaded', 'not_loaded'], entity_category=EntityCategory.DIAGNOSTIC, value=lambda adv: 'loaded' if adv.calibrated else 'not_loaded')
CAL_GENERATION = DroSensorDescription(key='cal_generation', translation_key='cal_generation', entity_category=EntityCategory.DIAGNOSTIC, value=lambda adv: None if adv.cal_generation == 0 else f'{adv.cal_generation:02X}')
RSSI = DroSensorDescription(key='rssi', translation_key='rssi', device_class=SensorDeviceClass.SIGNAL_STRENGTH, native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT, state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False, value=lambda adv: None)

async def async_setup_entry(hass, entry: GrowbudDroConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [DroSensor(coordinator, description) for description in SENSORS]
    entities.append(DroSensor(coordinator, GROW_MEDIUM))
    entities.append(DroSensor(coordinator, CAL_GENERATION))
    entities.append(DroSensor(coordinator, CALIBRATION))
    entities.append(DroRssiSensor(coordinator, RSSI))
    async_add_entities(entities)

class DroEntity:
    _attr_has_entity_name = True

    def __init__(self, coordinator: DroBleCoordinator, description: DroSensorDescription) -> None:
        self.coordinator = coordinator
        self.entity_description = description
        self._attr_unique_id = f'{coordinator.address}_{description.key}'

    @property
    def device_info(self) -> DeviceInfo:
        advertisement = self.coordinator.data
        return DeviceInfo(identifiers={(DOMAIN, self.coordinator.address)}, connections={(CONNECTION_BLUETOOTH, self.coordinator.address)}, manufacturer=MANUFACTURER, model=advertisement.model if advertisement else 'Dro', name=f'Dro {self.coordinator.serial}', serial_number=self.coordinator.serial, sw_version=advertisement.firmware if advertisement else None)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self.coordinator.available and self.coordinator.data is not None

class DroSensor(DroEntity, SensorEntity):
    entity_description: DroSensorDescription

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        return self.entity_description.value(self.coordinator.data) is not None

    @property
    def native_value(self) -> float | int | None:
        if (advertisement := self.coordinator.data) is None:
            return None
        return self.entity_description.value(advertisement)

class DroRssiSensor(DroEntity, SensorEntity):

    @property
    def native_value(self) -> int | None:
        return self.coordinator.rssi
