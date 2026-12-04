from __future__ import annotations
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, INPUT_KIND_NONE, MANUFACTURER, MODEL, ChannelState
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .protocol import CalSnapshot, ChannelSnapshot, ControllerSnapshot, DroSnapshot, OutletSnapshot

def live_is_on(state: int) -> bool | None:
    if state in (ChannelState.ON, ChannelState.OPEN):
        return True
    if state in (ChannelState.OFF, ChannelState.CLOSED):
        return False
    return None

def live_is_closed(state: int) -> bool | None:
    on = live_is_on(state)
    if on is None:
        return None
    return not on

def channel_stroke_ms(channel: ChannelSnapshot) -> int:
    return channel.stroke_units * 10

@callback
def async_add_supported_entities(entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback, candidates: list[Entity]) -> None:
    pending = list(candidates)

    @callback
    def add_new() -> None:
        supported = [entity for entity in pending if entity.available]
        if not supported:
            return
        pending[:] = [entity for entity in pending if entity not in supported]
        async_add_entities(supported)
    entry.async_on_unload(entry.runtime_data.async_add_listener(add_new))
    add_new()

def primary_input_ok(snapshot: ControllerSnapshot) -> bool:
    port = snapshot.input_port
    if port >= len(snapshot.channels):
        return False
    channel = snapshot.channels[port]
    if channel.input_kind == INPUT_KIND_NONE:
        return False
    return channel.input_valid

class GrowbudEntity(CoordinatorEntity[GrowbudCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: GrowbudCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f'{coordinator.serial}_{key}'

    @property
    def snapshot(self) -> ControllerSnapshot:
        return self.coordinator.data

    @property
    def device_info(self) -> DeviceInfo:
        snap = self.snapshot
        return DeviceInfo(identifiers={(DOMAIN, self.coordinator.serial)}, manufacturer=MANUFACTURER, model=MODEL, name='Growbud Controller', serial_number=self.coordinator.printed_serial, sw_version=snap.fw_version_label, hw_version=str(snap.identity.hardware_rev))

class GrowbudChannelEntity(GrowbudEntity):

    def __init__(self, coordinator: GrowbudCoordinator, channel: int, key: str) -> None:
        super().__init__(coordinator, f'ch{channel}_{key}')
        self._channel = channel

    @property
    def channel(self) -> ChannelSnapshot:
        return self.snapshot.channels[self._channel]

    @property
    def device_info(self) -> DeviceInfo:
        ch = self.channel
        parent = dr.async_get(self.hass).async_get_device_by_identifier((DOMAIN, self.coordinator.serial), self.coordinator.config_entry.entry_id)
        info = DeviceInfo(identifiers={(DOMAIN, f'{self.coordinator.serial}_ch{self._channel}')}, manufacturer=MANUFACTURER, model=ch.type_name, name=f'Channel {self._channel + 1}')
        if parent is not None:
            info['via_device_id'] = parent.id
        return info

class GrowbudOutletEntity(GrowbudEntity):

    def __init__(self, coordinator: GrowbudCoordinator, slot: int, key: str, address: str) -> None:
        super().__init__(coordinator, f"outlet{address.replace(':', '')}_{key}")
        self._slot = slot
        self._address = address

    @property
    def outlet(self) -> OutletSnapshot | None:
        for entry in self.snapshot.outlets:
            if entry.address == self._address:
                return entry
        return None

    @property
    def slot(self) -> int:
        entry = self.outlet
        return entry.slot if entry is not None else self._slot

    @property
    def available(self) -> bool:
        entry = self.outlet
        return super().available and entry is not None and entry.available

    @property
    def device_info(self) -> DeviceInfo:
        parent = dr.async_get(self.hass).async_get_device_by_identifier((DOMAIN, self.coordinator.serial), self.coordinator.config_entry.entry_id)
        info = DeviceInfo(identifiers={(DOMAIN, f'{self.coordinator.serial}_outlet_{self._address}')}, manufacturer='MOKO', model='LW005-MP', name=f'Outlet {self._address[-5:]}', connections={(dr.CONNECTION_BLUETOOTH, self._address)})
        if parent is not None:
            info['via_device_id'] = parent.id
        return info

class GrowbudDroEntity(GrowbudEntity):

    def __init__(self, coordinator: GrowbudCoordinator, slot: int, key: str, serial: int) -> None:
        super().__init__(coordinator, f'dro{serial}_{key}')
        self._slot = slot
        self._dro_serial = serial

    @property
    def dro(self) -> DroSnapshot | None:
        for sample in self.snapshot.sensors:
            if sample.serial == self._dro_serial:
                return sample
        return None

    @property
    def cal(self) -> CalSnapshot | None:
        sample = self.dro
        if sample is None:
            return None
        for entry in self.snapshot.cal:
            if entry.slot == sample.slot:
                return entry
        return None

    @property
    def available(self) -> bool:
        sample = self.dro
        return super().available and sample is not None and sample.reading_available(self.coordinator.stale_seconds)

    @property
    def device_info(self) -> DeviceInfo:
        parent = dr.async_get(self.hass).async_get_device_by_identifier((DOMAIN, self.coordinator.serial), self.coordinator.config_entry.entry_id)
        label = f'{self._dro_serial:08X}'
        info = DeviceInfo(identifiers={(DOMAIN, f'{self.coordinator.serial}_dro_{self._dro_serial}')}, manufacturer=MANUFACTURER, model=self.dro.product_name if self.dro is not None else 'Growbud Sensor', name=f'{self.dro.product_name} {label}' if self.dro is not None else f'Growbud Sensor {label}', serial_number=label)
        if parent is not None:
            info['via_device_id'] = parent.id
        return info

class GrowbudCalEntity(GrowbudDroEntity):

    @property
    def available(self) -> bool:
        cal = self.cal
        return self.coordinator.last_update_success and self.dro is not None and (cal is not None) and cal.environment_available
