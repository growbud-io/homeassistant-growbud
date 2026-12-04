from __future__ import annotations
from typing import Final
from homeassistant.components.modbus import async_get_unit
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from modbus_connection import ModbusError
from .const import DOMAIN, MANUFACTURER, MODEL, is_ble_sensor
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator, connection_params, unit_id_of
from .device import ConnectionLostError, GrowbudController, RejectedWriteError
from .extension import EXTENSION
from .protocol import ProtocolError
PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.FAN, Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH, Platform.TEXT, Platform.VALVE]

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry) -> bool:
    if is_ble_sensor(entry.data):
        from . import dro
        return await dro.async_setup_entry(hass, entry)
    remote = EXTENSION.is_remote(entry.data)
    if remote:
        unit, ext_state = await EXTENSION.async_unit_for_entry(hass, entry)
    else:
        try:
            unit = async_get_unit(hass, entry, connection_params(entry.data), unit_id_of(entry.data))
        except HomeAssistantError as err:
            raise ConfigEntryNotReady(str(err)) from err
        ext_state = EXTENSION.wired_state(unit, entry.unique_id)
    controller = GrowbudController(unit, expected_serial=entry.unique_id, readers=EXTENSION.snapshot_readers())
    try:
        snapshot = await controller.async_identify()
    except (ConnectionLostError, ModbusError) as err:
        raise ConfigEntryNotReady(str(err)) from err
    except ProtocolError as err:
        raise ConfigEntryError(str(err)) from err
    if entry.unique_id and str(snapshot.serial) != entry.unique_id:
        raise ConfigEntryError('This Controller serial does not match the configured device')
    if not remote:
        try:
            await controller.async_pin_slave_role()
        except (ConnectionLostError, ModbusError) as err:
            raise ConfigEntryNotReady(str(err)) from err
        except (ProtocolError, RejectedWriteError) as err:
            raise ConfigEntryError(str(err)) from err
    coordinator = GrowbudCoordinator(hass, entry, controller)
    EXTENSION.attach(coordinator, ext_state)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    snap = coordinator.data
    dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, coordinator.serial)}, manufacturer=MANUFACTURER, model=MODEL, name='Growbud Controller', serial_number=coordinator.printed_serial, sw_version=snap.fw_version_label, hw_version=str(snap.identity.hardware_rev))
    _async_retire_entities(hass, entry, coordinator.serial)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    EXTENSION.after_setup(hass, entry, coordinator)
    return True
_RETIRED_ENTITY_KEYS: Final = (('sensor', 'vboost'), ('binary_sensor', 'leak_enabled'), ('switch', 'leak_detection'))
_RETIRED_DRO_KEYS: Final = (('sensor', 'temperature'), ('sensor', 'cal_vwc'), ('sensor', 'cal_ec'), ('sensor', 'sample_age'), ('sensor', 'sample_sequence'))

def _async_retire_entities(hass: HomeAssistant, entry: GrowbudConfigEntry, serial: str) -> None:
    registry = er.async_get(hass)
    for platform, key in _RETIRED_ENTITY_KEYS:
        entity_id = registry.async_get_entity_id(platform, DOMAIN, f'{serial}_{key}')
        if entity_id is not None:
            registry.async_remove(entity_id)
    retired = {f'_{key}' for _platform, key in _RETIRED_DRO_KEYS}
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        unique = reg_entry.unique_id
        if '_dro' not in unique:
            continue
        if any((unique.endswith(suffix) for suffix in retired)):
            registry.async_remove(reg_entry.entity_id)

async def async_unload_entry(hass: HomeAssistant, entry: GrowbudConfigEntry) -> bool:
    if is_ble_sensor(entry.data):
        from . import dro
        return await dro.async_unload_entry(hass, entry)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    coordinator = getattr(entry, 'runtime_data', None)
    if coordinator is not None:
        EXTENSION.after_unload(hass, entry, coordinator)
    return True
