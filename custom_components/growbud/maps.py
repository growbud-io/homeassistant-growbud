from __future__ import annotations
import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from growbud_ha_core import maps as core
from homeassistant.components.modbus.const import CALL_TYPE_COIL, CALL_TYPE_REGISTER_HOLDING, CONF_DATA_TYPE, CONF_INPUT_TYPE, CONF_PRECISION, CONF_SCALE, DataType
from homeassistant.const import CONF_ADDRESS, CONF_SLAVE
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusError
from .const import CONF_MAPPING_ID, CONF_PLATFORM, CONF_WORD_ORDER, CONF_WRITE_TYPE, MAP_PLATFORM_NUMBER, MAP_PLATFORM_SWITCH, WORD_ORDER_BE
from .coordinator import GrowbudCoordinator
from .extension import EXTENSION
from .protocol import decode_mapped_value, mapped_register_count
validate_mapping = core.validate_mapping

def mapping_id_of(mapping: dict[str, Any]) -> str:
    return str(mapping[CONF_MAPPING_ID])

def unique_map_id(serial: str, mapping: dict[str, Any]) -> str:
    return f'{serial}_rmap_{mapping_id_of(mapping)}'

def _table_kind(mapping: dict[str, Any], key: str=CONF_INPUT_TYPE, default: str=CALL_TYPE_REGISTER_HOLDING) -> str | None:
    return core.table_kind(str(mapping.get(key, default)))

def _checked_number(mapping: dict[str, Any], value: int | bool) -> int:
    try:
        return core.checked_number(mapping, value)
    except ValueError as err:
        raise HomeAssistantError(str(err)) from err

async def _async_wake_read(read: Callable[[], Awaitable[Any]], mapping: dict[str, Any]) -> Any:
    attempts, settle = core.wake_policy(mapping)
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return await read()
        except (ModbusError, *EXTENSION.errors) as err:
            last = err
            if attempt + 1 < attempts and settle > 0:
                await asyncio.sleep(settle)
    assert last is not None
    raise last

async def _async_read_wired(coordinator: GrowbudCoordinator, mapping: dict[str, Any]) -> int | float | bool | None:
    slave = int(mapping.get(CONF_SLAVE, 1))
    unit = coordinator.unit_for_slave(slave)
    address = int(mapping[CONF_ADDRESS])
    kind = _table_kind(mapping)
    if kind == 'coil':
        bits = await _async_wake_read(lambda: unit.read_coils(address, 1), mapping)
        return bool(bits[0]) if bits else None
    if kind == 'discrete':
        bits = await _async_wake_read(lambda: unit.read_discrete_inputs(address, 1), mapping)
        return bool(bits[0]) if bits else None
    data_type = str(mapping.get(CONF_DATA_TYPE, DataType.UINT16))
    count = mapped_register_count(data_type)
    if kind == 'input':
        words = await _async_wake_read(lambda: unit.read_input_registers(address, count), mapping)
    else:
        words = await _async_wake_read(lambda: unit.read_holding_registers(address, count), mapping)
    precision = mapping.get(CONF_PRECISION)
    return decode_mapped_value(words, data_type, str(mapping.get(CONF_WORD_ORDER, WORD_ORDER_BE)), float(mapping.get(CONF_SCALE, 1)), int(precision) if precision is not None else None)

async def async_read_mapping(coordinator: GrowbudCoordinator, mapping: dict[str, Any]) -> int | float | bool | None:
    if coordinator.maps_are_wired:
        return await _async_read_wired(coordinator, mapping)
    return await EXTENSION.async_read_mapping(coordinator, mapping)

async def _async_write_wired(coordinator: GrowbudCoordinator, mapping: dict[str, Any], value: int | bool) -> None:
    unit = coordinator.unit_for_slave(int(mapping.get(CONF_SLAVE, 1)))
    address = int(mapping[CONF_ADDRESS])
    platform = mapping.get(CONF_PLATFORM)
    if platform == MAP_PLATFORM_SWITCH:
        if _table_kind(mapping, CONF_WRITE_TYPE, CALL_TYPE_COIL) == 'coil':
            await unit.write_coil(address, bool(value))
        else:
            await unit.write_register(address, int(value))
    elif platform == MAP_PLATFORM_NUMBER:
        await unit.write_register(address, _checked_number(mapping, value))
    else:
        raise HomeAssistantError('This mapping cannot be written')

async def async_write_mapping(coordinator: GrowbudCoordinator, mapping: dict[str, Any], value: int | bool) -> int | float | bool | None:
    try:
        if coordinator.maps_are_wired:
            await _async_write_wired(coordinator, mapping, value)
        else:
            await EXTENSION.async_write_mapping(coordinator, mapping, value)
        return await async_read_mapping(coordinator, mapping)
    except (ModbusError, *EXTENSION.errors) as err:
        raise HomeAssistantError(str(err)) from err
