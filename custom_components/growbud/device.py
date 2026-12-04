from __future__ import annotations
import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Protocol
from growbud_ha_core import device as core
from modbus_connection import IllegalDataAddressError, IllegalDataValueError, IllegalFunctionError, ModbusConnectionError, ModbusError, ModbusTimeoutError, ModbusUnit, ServerDeviceFailureError
from .const import LINK_BASE, LINK_COUNT, POLL_CAL_B_COUNT, POLL_CAL_B_START, POLL_CAL_COUNT, POLL_CAL_START, POLL_DEVICE_COUNT, POLL_DEVICE_START, POLL_LIVE_COUNT, POLL_LIVE_START, POLL_OUTLET_A_COUNT, POLL_OUTLET_A_START, POLL_OUTLET_B_COUNT, POLL_OUTLET_B_START, POLL_SENSOR_A_COUNT, POLL_SENSOR_A_START, POLL_SENSOR_B_COUNT, POLL_SENSOR_B_START
from .protocol import ChannelSnapshot, ControllerSnapshot, IdentityMismatchError, LinkStatus, ProtocolError, check_poll_windows, identify_device_block, parse_link_status, parse_snapshot
_LOGGER = logging.getLogger(__name__)

class SnapshotReader(Protocol):
    key: str

    async def async_read(self, unit: ModbusUnit) -> Any:
        ...

class ControllerError(Exception):
    pass

class ConnectionLostError(ControllerError):
    pass

class RejectedWriteError(ControllerError):

    def __init__(self, message: str='', *, refresh_failed: bool=False) -> None:
        super().__init__(message)
        self.refresh_failed = refresh_failed
_ERROR_KINDS: tuple[tuple[type[ModbusError], str], ...] = ((ModbusTimeoutError, 'timeout'), (ModbusConnectionError, 'connection'), (IllegalFunctionError, 'illegal_function'), (IllegalDataValueError, 'illegal_value'), (IllegalDataAddressError, 'illegal_address'), (ServerDeviceFailureError, 'device_failure'))

def _map_modbus_error(exc: ModbusError) -> ControllerError:
    kind = next((name for cls, name in _ERROR_KINDS if isinstance(exc, cls)), '')
    lost, message = core.modbus_error(kind, str(exc))
    return ConnectionLostError(message) if lost else RejectedWriteError(message)

def _planned[**P](plan: Callable[P, Any], *args: P.args, **kwargs: P.kwargs) -> Any:
    try:
        return plan(*args, **kwargs)
    except (TypeError, ValueError) as err:
        raise RejectedWriteError(str(err)) from err

class GrowbudController:

    def __init__(self, unit: ModbusUnit, expected_serial: int | str | None=None, readers: Iterable[SnapshotReader]=()) -> None:
        self._unit = unit
        self._lock = asyncio.Lock()
        self.snapshot: ControllerSnapshot | None = None
        self._pinned_serial: int | None = None
        self._outlets = core.OutletGate()
        self._outlet_cache: list[int] = []
        self._cal_supported: bool | None = None
        self._cal_cache: list[int] = []
        self._link = core.LinkGate()
        self._link_cache: LinkStatus | None = None
        self._readers = list(readers)
        if expected_serial is not None:
            self._pinned_serial = core.parse_expected_serial(expected_serial)

    @property
    def unit(self) -> ModbusUnit:
        return self._unit

    async def async_identify(self) -> ControllerSnapshot:
        return await self.async_refresh()

    async def async_refresh(self) -> ControllerSnapshot:
        async with self._lock:
            return await self._refresh_unlocked()

    async def async_pin_slave_role(self) -> None:
        async with self._lock:
            await self._assert_same_controller_unlocked()
            await self._write(*core.role_write())

    async def async_set_on(self, channel: int, on: bool) -> ControllerSnapshot:
        self._require_output(channel, onoff=True)
        return await self._grouped_writes([core.onoff_write(channel, on)])

    async def async_set_level(self, channel: int, percent: int) -> ControllerSnapshot:
        self._require_output(channel, level=True)
        return await self._grouped_writes([_planned(core.level_write, channel, percent)])

    async def async_pulse(self, channel: int, *, close: bool, duration_ms: int) -> ControllerSnapshot:
        self._require_output(channel, pulse=True)
        write = _planned(core.pulse_write, channel, duration_ms, close)
        return await self._grouped_writes([write])

    async def async_set_device_type(self, channel: int, device_type: int, *, dc_ack: bool=False) -> ControllerSnapshot:
        channel = _planned(core.check_channel, channel)
        snap = self._require_snapshot()
        write = _planned(core.device_type_write, snap, channel, device_type, dc_ack)
        return await self._grouped_writes([write])

    async def async_set_stroke_ms(self, channel: int, duration_ms: int) -> ControllerSnapshot:
        ch = self._channel_snapshot(channel)
        write = _planned(core.stroke_write, ch, channel, duration_ms)
        return await self._grouped_writes([write])

    async def async_set_input_kind(self, channel: int, kind: int) -> ControllerSnapshot:
        channel = _planned(core.check_channel, channel)
        write = _planned(core.input_kind_write, channel, kind)
        return await self._grouped_writes([write])

    async def async_set_dc_continuous(self, channel: int, allowed: bool) -> ControllerSnapshot:
        channel = _planned(core.check_channel, channel)
        self._require_device_cap('dc_continuous', 'Continuous DC output is not available')
        return await self._grouped_writes([core.dc_continuous_write(channel, allowed)])

    async def async_set_leak_enabled(self, enabled: bool) -> ControllerSnapshot:
        self._require_device_cap('leak', 'Leak detection is not available')
        return await self._grouped_writes([core.leak_enable_write(enabled)])

    async def async_set_comms_timeout(self, minutes: int) -> ControllerSnapshot:
        self._require_device_cap('comms_loss', 'Comms-loss timeout is not available')
        return await self._grouped_writes([_planned(core.comms_timeout_write, minutes)])

    async def async_set_clock(self, epoch_s: int) -> ControllerSnapshot:
        self._require_device_cap('clock', 'Clock set is not available')
        return await self._grouped_writes(_planned(core.clock_writes, epoch_s))

    async def _read_outlets_unlocked(self, device: list[int]) -> list[int]:
        if not identify_device_block(device).supports_outlets:
            return []
        if not self._outlets.due():
            return self._outlet_cache
        try:
            words = await self._unit.read_input_registers(POLL_OUTLET_A_START, POLL_OUTLET_A_COUNT) + await self._unit.read_input_registers(POLL_OUTLET_B_START, POLL_OUTLET_B_COUNT)
        except ModbusError:
            self._outlets.record_error()
            return self._outlet_cache
        self._outlet_cache = words
        self._outlets.record(words)
        return words

    async def async_switch_outlet(self, slot: int, on: bool) -> None:
        self._require_device_cap('outlets', 'Outlets are not available')
        write = _planned(core.outlet_switch_write, slot, on)
        async with self._lock:
            await self._write(*write)

    async def async_blink_identify(self) -> None:
        self._require_device_cap('identify', 'Identify is not available')
        async with self._lock:
            await self._write(*core.identify_write())

    async def async_write_group(self, writes: list[tuple[int, int]]) -> ControllerSnapshot:
        return await self._grouped_writes(writes)

    async def async_exclusive[T](self, op: Callable[[Callable[[int, int], Awaitable[None]]], Awaitable[T]]) -> T:
        async with self._lock:
            await self._assert_same_controller_unlocked()
            return await op(self._write)

    async def _grouped_writes(self, writes: Iterable[tuple[int, int]]) -> ControllerSnapshot:

        async def _write_all() -> None:
            for address, value in writes:
                await self._write(address, value)
        await self._grouped(_write_all)
        return self._require_snapshot()

    async def _grouped(self, op: Callable[[], Awaitable[None]]) -> ControllerSnapshot:
        async with self._lock:
            await self._assert_same_controller_unlocked()
            try:
                await op()
            except RejectedWriteError as err:
                try:
                    await self._refresh_unlocked()
                except (ConnectionLostError, ProtocolError, ControllerError) as refresh_err:
                    _LOGGER.debug('Refresh after rejected write failed: %s', refresh_err)
                    err.refresh_failed = True
                raise
            return await self._refresh_unlocked()

    async def _refresh_unlocked(self) -> ControllerSnapshot:
        try:
            live = await self._unit.read_input_registers(POLL_LIVE_START, POLL_LIVE_COUNT)
            device = await self._unit.read_input_registers(POLL_DEVICE_START, POLL_DEVICE_COUNT)
            sensors_a = await self._unit.read_input_registers(POLL_SENSOR_A_START, POLL_SENSOR_A_COUNT)
            sensors_b = await self._unit.read_input_registers(POLL_SENSOR_B_START, POLL_SENSOR_B_COUNT)
        except ModbusError as err:
            raise _map_modbus_error(err) from err
        check_poll_windows(live, device, sensors_a, sensors_b)
        outlets = await self._read_outlets_unlocked(device)
        cal = await self._read_cal_unlocked()
        snapshot = parse_snapshot(live, device, sensors_a + sensors_b, outlets, cal)
        for reader in self._readers:
            snapshot.extras[reader.key] = await reader.async_read(self._unit)
        snapshot.link = await self._read_link_unlocked()
        self._bind_serial(snapshot.serial)
        self.snapshot = snapshot
        return snapshot

    async def _read_cal_unlocked(self) -> list[int]:
        if self._cal_supported is False:
            return []
        try:
            words = await self._unit.read_input_registers(POLL_CAL_START, POLL_CAL_COUNT) + await self._unit.read_input_registers(POLL_CAL_B_START, POLL_CAL_B_COUNT)
        except (IllegalDataAddressError, IllegalFunctionError):
            self._cal_supported = False
            return []
        except ModbusError:
            return self._cal_cache
        self._cal_supported = True
        self._cal_cache = words
        return words

    @property
    def cal_supported(self) -> bool:
        return self._cal_supported is not False

    async def async_set_medium(self, slot: int, medium: int) -> ControllerSnapshot:
        write = _planned(core.cal_medium_write, slot, medium)
        return await self._grouped(lambda: self._write(*write))

    async def async_set_sensor_read_period(self, slot: int, period_s: int) -> ControllerSnapshot:
        write = _planned(core.cal_read_period_write, slot, period_s)
        return await self._grouped(lambda: self._write(*write))

    async def async_set_sensor_vwc_early_read(self, slot: int, enabled: bool) -> ControllerSnapshot:
        write = _planned(core.cal_vwc_early_write, slot, enabled)
        return await self._grouped(lambda: self._write(*write))

    async def _read_link_unlocked(self, *, force: bool=False) -> LinkStatus | None:
        due = self._link.due(force, self._link_cache)
        if due is None:
            return None
        if not due:
            return self._link_cache
        try:
            words = await self._unit.read_input_registers(LINK_BASE, LINK_COUNT)
        except (IllegalDataAddressError, IllegalFunctionError):
            self._link.record_unsupported()
            return None
        except ModbusError:
            self._link.record_error()
            return self._link_cache
        self._link.record_read()
        try:
            status = parse_link_status(words)
        except ProtocolError:
            return self._link_cache
        self._link_cache = status
        return status

    @property
    def link_supported(self) -> bool:
        return self._link.supported

    async def async_link_sensor(self, serial: int) -> ControllerSnapshot:
        return await self._async_commit_link(serial, link=True)

    async def async_unlink_sensor(self, serial: int) -> ControllerSnapshot:
        return await self._async_commit_link(serial, link=False)

    async def _async_commit_link(self, serial: int, *, link: bool) -> ControllerSnapshot:
        writes = _planned(core.link_writes, serial, link, self.link_supported)
        async with self._lock:
            await self._assert_same_controller_unlocked()
            for address, value in writes:
                await self._write(address, value)
            status = await self._read_link_unlocked(force=True)
        if status is None:
            raise RejectedWriteError('The Controller did not report the link result')
        if status.refusal is not None:
            raise RejectedWriteError(status.refusal)
        return await self.async_refresh()

    async def _assert_same_controller_unlocked(self) -> None:
        try:
            device = await self._unit.read_input_registers(POLL_DEVICE_START, POLL_DEVICE_COUNT)
        except ModbusError as err:
            raise _map_modbus_error(err) from err
        if len(device) != POLL_DEVICE_COUNT:
            raise ProtocolError('Device block is truncated')
        identity = identify_device_block(device)
        self._bind_serial(identity.serial)

    def _bind_serial(self, serial: int) -> None:
        if self._pinned_serial is None:
            self._pinned_serial = serial
            return
        if serial != self._pinned_serial:
            raise IdentityMismatchError('A different Controller answered on this connection')

    async def _write(self, address: int, value: int) -> None:
        try:
            await self._unit.write_register(address, value)
        except ModbusError as err:
            raise _map_modbus_error(err) from err

    def _require_snapshot(self) -> ControllerSnapshot:
        if self.snapshot is None:
            raise ConnectionLostError('No Controller data yet')
        return self.snapshot

    def _channel_snapshot(self, channel: int) -> ChannelSnapshot:
        channel = _planned(core.check_channel, channel)
        return self._require_snapshot().channels[channel]

    def _require_output(self, channel: int, *, onoff: bool=False, pulse: bool=False, level: bool=False) -> ChannelSnapshot:
        ch = self._channel_snapshot(channel)
        _planned(core.require_output, ch, onoff=onoff, pulse=pulse, level=level)
        return ch

    def _require_device_cap(self, feature: str, message: str) -> None:
        if not getattr(self._require_snapshot().identity, f'supports_{feature}'):
            raise RejectedWriteError(message)

async def async_probe(unit: ModbusUnit) -> ControllerSnapshot:
    try:
        device = await unit.read_input_registers(POLL_DEVICE_START, POLL_DEVICE_COUNT)
    except ModbusError as err:
        raise _map_modbus_error(err) from err
    identity = identify_device_block(device)
    controller = GrowbudController(unit, expected_serial=identity.serial)
    return await controller.async_refresh()
