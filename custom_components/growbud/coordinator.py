from __future__ import annotations
import logging
from datetime import timedelta
from typing import Any
from homeassistant.components.modbus import async_get_unit
from homeassistant.components.modbus.const import CONF_BAUDRATE, CONF_BYTESIZE, CONF_PARITY, CONF_STOPBITS
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError, ModbusSerialParams, ModbusTcpParams
from .const import CONF_CONNECTION_TYPE, CONF_MAP_TRANSPORT, CONF_REMOTE_MAPS, CONF_SCAN_INTERVAL, CONF_STALE_SECONDS, CONF_UNIT_ID, DEFAULT_BAUDRATE, DEFAULT_BYTESIZE, DEFAULT_PARITY, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL, DEFAULT_STALE_SECONDS, DEFAULT_STOPBITS, DEFAULT_UNIT_ID, MAP_TRANSPORT_OTHER, MAP_TRANSPORT_WIRED, TYPE_RTU_OVER_TCP, TYPE_SERIAL, TYPE_TCP, ChannelState, DeviceType
from .device import ConnectionLostError, ControllerError, GrowbudController, RejectedWriteError
from .extension import EXTENSION
from .protocol import ControllerSnapshot, ProtocolError, printed_serial
_LOGGER = logging.getLogger(__name__)
type GrowbudConfigEntry = ConfigEntry[GrowbudCoordinator]

def outputs_are_active(coordinator: Any | None) -> bool:
    if coordinator is None or getattr(coordinator, 'data', None) is None:
        return False
    for channel in coordinator.data.channels:
        if channel.device_type == DeviceType.UNCONFIGURED:
            continue
        if channel.state in (ChannelState.UNKNOWN, ChannelState.ON, ChannelState.OPEN):
            return True
    return False

def connection_params(data: dict[str, Any]) -> ModbusTcpParams | ModbusSerialParams:
    conn = data[CONF_CONNECTION_TYPE]
    if conn not in (TYPE_TCP, TYPE_RTU_OVER_TCP, TYPE_SERIAL):
        raise ValueError('This entry has no Modbus connection of its own')
    if conn == TYPE_SERIAL:
        return ModbusSerialParams(device=data[CONF_DEVICE], baudrate=data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE), bytesize=data.get(CONF_BYTESIZE, DEFAULT_BYTESIZE), parity=data.get(CONF_PARITY, DEFAULT_PARITY), stopbits=data.get(CONF_STOPBITS, DEFAULT_STOPBITS))
    framer = 'rtu' if conn == TYPE_RTU_OVER_TCP else 'socket'
    return ModbusTcpParams(host=data[CONF_HOST], port=data.get(CONF_PORT, DEFAULT_PORT), framer=framer)

def unit_id_of(data: dict[str, Any]) -> int:
    return int(data.get(CONF_UNIT_ID, DEFAULT_UNIT_ID))

class GrowbudCoordinator(DataUpdateCoordinator[ControllerSnapshot]):
    config_entry: GrowbudConfigEntry

    def __init__(self, hass: HomeAssistant, entry: GrowbudConfigEntry, controller: GrowbudController) -> None:
        bounds = EXTENSION.scan_bounds(dict(entry.data))
        if bounds is not None:
            default, minimum = bounds
            interval = max(int(entry.options.get(CONF_SCAN_INTERVAL, default)), minimum)
        else:
            interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        self._slave_units: dict[int, Any] = {}
        super().__init__(hass, _LOGGER, name=f'Growbud Controller {entry.unique_id}', config_entry=entry, update_interval=timedelta(seconds=interval))
        self.controller = controller
        self.extension_state: Any = None
        self.map_states: dict[str, Any] = {}
        self._map_failed: set[str] = set()

    @property
    def serial(self) -> str:
        assert self.config_entry.unique_id is not None
        return self.config_entry.unique_id

    @property
    def printed_serial(self) -> str:
        return printed_serial(int(self.serial))

    @property
    def stale_seconds(self) -> int:
        return int(self.config_entry.options.get(CONF_STALE_SECONDS, DEFAULT_STALE_SECONDS))

    @property
    def maps_are_wired(self) -> bool:
        return not EXTENSION.is_remote(dict(self.config_entry.data))

    @property
    def remote_maps(self) -> list[dict[str, Any]]:
        maps = self.config_entry.options.get(CONF_REMOTE_MAPS, [])
        if not isinstance(maps, list):
            return []
        wanted = MAP_TRANSPORT_WIRED if self.maps_are_wired else MAP_TRANSPORT_OTHER
        return [mapping for mapping in maps if str(mapping.get(CONF_MAP_TRANSPORT, MAP_TRANSPORT_OTHER)) == wanted]

    def unit_for_slave(self, slave: int) -> Any:
        cached = self._slave_units.get(slave)
        if cached is not None:
            return cached
        unit = async_get_unit(self.hass, self.config_entry, connection_params(dict(self.config_entry.data)), slave)
        self._slave_units[slave] = unit
        return unit

    async def _async_update_data(self) -> ControllerSnapshot:
        try:
            EXTENSION.check_available(self)
            snapshot = await self.controller.async_refresh()
            await self._refresh_maps()
            return snapshot
        except ConnectionLostError as err:
            raise UpdateFailed(str(err)) from err
        except ProtocolError as err:
            raise UpdateFailed(str(err)) from err
        except ControllerError as err:
            raise UpdateFailed(str(err)) from err
        except EXTENSION.errors as err:
            raise UpdateFailed(str(err)) from err

    async def _refresh_maps(self) -> None:
        if not self.remote_maps:
            return
        if not self.maps_are_wired and (not EXTENSION.maps_ready(self)):
            return
        from .maps import async_read_mapping
        for mapping in self.remote_maps:
            mapping_id = str(mapping.get('id', ''))
            if not mapping_id:
                continue
            try:
                self.map_states[mapping_id] = await async_read_mapping(self, mapping)
            except (ControllerError, ProtocolError, ModbusError, *EXTENSION.errors) as err:
                self.map_states[mapping_id] = None
                if mapping_id not in self._map_failed:
                    self._map_failed.add(mapping_id)
                    _LOGGER.warning('Remote map %s is unreadable: %s', mapping_id, err)
            else:
                if mapping_id in self._map_failed:
                    self._map_failed.discard(mapping_id)
                    _LOGGER.info('Remote map %s reads again', mapping_id)

    async def async_apply(self, op) -> ControllerSnapshot:
        try:
            snapshot = await op()
        except RejectedWriteError as err:
            if err.refresh_failed:
                self.async_set_update_error(err)
            elif self.controller.snapshot is not None:
                self.async_set_updated_data(self.controller.snapshot)
            raise HomeAssistantError(str(err)) from err
        except ConnectionLostError as err:
            self.async_set_update_error(err)
            raise HomeAssistantError(str(err)) from err
        except ProtocolError as err:
            self.async_set_update_error(err)
            raise HomeAssistantError(str(err)) from err
        self.async_set_updated_data(snapshot)
        return snapshot
