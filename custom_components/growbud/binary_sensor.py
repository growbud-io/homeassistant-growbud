from __future__ import annotations
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, GrowbudEntity

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [LeakSensor(coordinator), Leak1Sensor(coordinator), Leak2Sensor(coordinator), CommsLossSensor(coordinator), ClockValidSensor(coordinator), ScheduleActiveSensor(coordinator), DeviceFaultPresentSensor(coordinator), DcAckSensor(coordinator)]
    for index in range(CHANNEL_COUNT):
        entities.append(ChannelInputValidSensor(coordinator, index))
    async_add_entities(entities)

class LeakSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'leak'
    _attr_device_class = BinarySensorDeviceClass.MOISTURE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'leak')

    @property
    def is_on(self) -> bool:
        return self.snapshot.leak_state

class Leak1Sensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'leak_1'
    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'leak_1')

    @property
    def is_on(self) -> bool:
        return self.snapshot.leak_1

class Leak2Sensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'leak_2'
    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'leak_2')

    @property
    def is_on(self) -> bool:
        return self.snapshot.leak_2

class CommsLossSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'comms_loss'
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'comms_loss')

    @property
    def is_on(self) -> bool:
        return self.snapshot.comms_loss

class ClockValidSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'clock_valid'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'clock_valid')

    @property
    def is_on(self) -> bool:
        return self.snapshot.clock_valid

class ScheduleActiveSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'schedule_active'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'schedule_active')

    @property
    def is_on(self) -> bool:
        return self.snapshot.schedule_active

class DeviceFaultPresentSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'device_fault_present'
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'device_fault_present')

    @property
    def is_on(self) -> bool:
        return self.snapshot.device_fault != 0

class DcAckSensor(GrowbudEntity, BinarySensorEntity):
    _attr_translation_key = 'dc_ack'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator) -> None:
        super().__init__(coordinator, 'dc_ack')

    @property
    def is_on(self) -> bool:
        return self.snapshot.dc_ack

class ChannelInputValidSensor(GrowbudChannelEntity, BinarySensorEntity):
    _attr_translation_key = 'input_valid'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'input_valid')

    @property
    def is_on(self) -> bool:
        return self.channel.input_valid
