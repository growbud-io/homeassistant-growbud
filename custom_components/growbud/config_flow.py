from __future__ import annotations
import secrets
from typing import Any
import voluptuous as vol
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.components.modbus.const import CALL_TYPE_COIL, CALL_TYPE_DISCRETE, CALL_TYPE_REGISTER_HOLDING, CALL_TYPE_REGISTER_INPUT, CONF_DATA_TYPE, CONF_INPUT_TYPE, CONF_PRECISION, CONF_SCALE, DataType
from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_ADDRESS, CONF_DEVICE, CONF_HOST, CONF_NAME, CONF_PORT, CONF_SLAVE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode, SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode, SerialPortSelector, TextSelector
from modbus_connection import ModbusError
from .const import CONF_BAUDRATE, CONF_BYTESIZE, CONF_CONNECTION_TYPE, CONF_MAP_TRANSPORT, CONF_MAPPING_ID, CONF_MAX, CONF_MIN, CONF_PARITY, CONF_PLATFORM, CONF_REMOTE_MAPS, CONF_SCAN_INTERVAL, CONF_SENSOR_SERIAL, CONF_STALE_SECONDS, CONF_STEP, CONF_STOPBITS, CONF_UNIT_ID, CONF_WORD_ORDER, CONF_WRITE_TYPE, DEFAULT_BAUDRATE, DEFAULT_BYTESIZE, DEFAULT_PARITY, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL, DEFAULT_STALE_SECONDS, DEFAULT_STOPBITS, DEFAULT_UNIT_ID, DOMAIN, KIND_BLE_SENSOR, MAP_PLATFORM_NUMBER, MAP_PLATFORM_SENSOR, MAP_PLATFORM_SWITCH, MAP_TRANSPORT_OTHER, MAP_TRANSPORT_WIRED, TYPE_RTU_OVER_TCP, TYPE_SERIAL, TYPE_TCP, WORD_ORDER_BE, WORD_ORDER_LE, is_ble_sensor
from .coordinator import GrowbudCoordinator, connection_params, outputs_are_active, unit_id_of
from .device import ConnectionLostError, async_probe
from .dro.config_flow import DroFlowMixin
from .extension import EXTENSION
from .library import LibraryError, bus_conflict, default_entry_ids, device_label, entry_label, factory_slave_address, library_available, library_device, library_devices, mappings_for_device
from .maps import validate_mapping
from .protocol import BlankIdentityError, ForeignDeviceError, LegacyFirmwareError, printed_serial, sensor_family
UNIT_SELECTOR = vol.All(NumberSelector(NumberSelectorConfig(min=1, max=247, mode=NumberSelectorMode.BOX)), vol.Coerce(int))
PORT_SELECTOR = vol.All(NumberSelector(NumberSelectorConfig(min=1, max=65535, mode=NumberSelectorMode.BOX)), vol.Coerce(int))
STEP_TCP_SCHEMA = vol.Schema({vol.Required(CONF_HOST): TextSelector(), vol.Required(CONF_PORT, default=DEFAULT_PORT): PORT_SELECTOR, vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): UNIT_SELECTOR})
STEP_SERIAL_SCHEMA = vol.Schema({vol.Required(CONF_DEVICE): SerialPortSelector(), vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.All(NumberSelector(NumberSelectorConfig(min=1, mode=NumberSelectorMode.BOX)), vol.Coerce(int)), vol.Required(CONF_BYTESIZE, default=DEFAULT_BYTESIZE): vol.In([7, 8]), vol.Required(CONF_PARITY, default=DEFAULT_PARITY): SelectSelector(SelectSelectorConfig(options=['N', 'E', 'O'], mode=SelectSelectorMode.DROPDOWN)), vol.Required(CONF_STOPBITS, default=DEFAULT_STOPBITS): vol.In([1, 2]), vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): UNIT_SELECTOR})

def _parse_sensor_serial(raw: str) -> int | None:
    if len(raw) != 8:
        return None
    try:
        serial = int(raw, 16)
    except ValueError:
        return None
    if sensor_family(serial) is None:
        return None
    return serial

def _error_key(exc: Exception) -> str:
    ext_key = EXTENSION.error_key(exc)
    if ext_key is not None:
        return ext_key
    if isinstance(exc, ForeignDeviceError):
        return 'not_growbud_controller'
    if isinstance(exc, LegacyFirmwareError):
        return 'legacy_firmware'
    if isinstance(exc, BlankIdentityError):
        return 'blank_identity'
    if isinstance(exc, (ConnectionLostError, ModbusError, HomeAssistantError)):
        return 'cannot_connect'
    return 'unknown'

def _outputs_active(coordinator: GrowbudCoordinator | None) -> bool:
    return outputs_are_active(coordinator)

async def _async_probe(hass: HomeAssistant, data: dict[str, Any]) -> str:
    params = connection_params(data)
    async with async_get_temporary_unit(hass, params, unit_id_of(data)) as unit:
        snapshot = await async_probe(unit)
    return snapshot.unique_id

class GrowbudConfigFlow(DroFlowMixin, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return self.async_show_menu(step_id='user', menu_options=[TYPE_TCP, TYPE_RTU_OVER_TCP, TYPE_SERIAL, KIND_BLE_SENSOR])

    async def async_step_tcp(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_connection_step(TYPE_TCP, STEP_TCP_SCHEMA, user_input)

    async def async_step_rtuovertcp(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_connection_step(TYPE_RTU_OVER_TCP, STEP_TCP_SCHEMA, user_input)

    async def async_step_serial(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_connection_step(TYPE_SERIAL, STEP_SERIAL_SCHEMA, user_input)

    async def _async_connection_step(self, connection_type: str, schema: vol.Schema, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_CONNECTION_TYPE: connection_type, **user_input}
            if connection_type != TYPE_SERIAL:
                data[CONF_HOST] = str(data[CONF_HOST]).strip().lower()
            try:
                serial = await _async_probe(self.hass, data)
            except Exception as err:
                key = _error_key(err)
                errors['base'] = key
                placeholders['error'] = str(err)
            else:
                await self.async_set_unique_id(serial)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=f'Growbud Controller {printed_serial(int(serial))}', data=data)
        return self.async_show_form(step_id=connection_type, data_schema=schema, errors=errors, description_placeholders=placeholders)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        restoring = EXTENSION.is_remote(entry.data)
        wired, reset_note = EXTENSION.reconfigure_defaults(entry)
        connection_type = wired.get(CONF_CONNECTION_TYPE, TYPE_TCP)
        schema = STEP_SERIAL_SCHEMA if connection_type == TYPE_SERIAL else STEP_TCP_SCHEMA
        suggested = wired
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {'error': '', 'reset_note': reset_note}
        if user_input is not None:
            data = {CONF_CONNECTION_TYPE: connection_type, **user_input}
            if connection_type != TYPE_SERIAL:
                data[CONF_HOST] = str(data[CONF_HOST]).strip().lower()
            was_loaded = entry.state is ConfigEntryState.LOADED
            coordinator = entry.runtime_data if was_loaded else None
            if _outputs_active(coordinator):
                errors['base'] = 'outputs_active'
                return self.async_show_form(step_id='reconfigure', data_schema=self.add_suggested_values_to_schema(schema, suggested), errors=errors, description_placeholders=placeholders)
            unloaded = False
            if was_loaded and (not restoring):
                if not await self.hass.config_entries.async_unload(entry.entry_id):
                    errors['base'] = 'unknown'
                    return self.async_show_form(step_id='reconfigure', data_schema=self.add_suggested_values_to_schema(schema, suggested), errors=errors)
                unloaded = True

            async def _restore() -> None:
                if unloaded and was_loaded:
                    await self.hass.config_entries.async_setup(entry.entry_id)
            try:
                serial = await _async_probe(self.hass, data)
            except Exception as err:
                await _restore()
                errors['base'] = _error_key(err)
                placeholders['error'] = str(err)
            else:
                if entry.unique_id and serial != entry.unique_id:
                    await _restore()
                    return self.async_abort(reason='wrong_device')
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(step_id='reconfigure', data_schema=self.add_suggested_values_to_schema(schema, suggested), errors=errors, description_placeholders=placeholders)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return GrowbudOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        return not is_ble_sensor(dict(config_entry.data))

class GrowbudOptionsFlow(*EXTENSION.options_mixins, OptionsFlowWithReload):

    def __init__(self) -> None:
        super().__init__()
        self._library_device: dict[str, Any] | None = None
        self._library_slave: int = 1

    def _menu_options(self) -> list[str]:
        entry = self.config_entry
        ext_menu = EXTENSION.options_menu(self.hass, entry)
        if ext_menu is not None:
            return ext_menu
        options = ['poll', *EXTENSION.extra_menu(self.hass, entry)]
        if self._link_supported():
            options.append('link_sensor')
            if self._linked_sensors():
                options.append('unlink_sensor')
        if library_available():
            options.append('add_library_device')
        options.append('add_sensor')
        if entry.options.get(CONF_REMOTE_MAPS):
            options.append('remove_map')
        return options

    def _coordinator(self) -> GrowbudCoordinator | None:
        return getattr(self.config_entry, 'runtime_data', None)

    def _link_supported(self) -> bool:
        coordinator = self._coordinator()
        if coordinator is None:
            return False
        return coordinator.controller.link_supported

    def _linked_sensors(self) -> list:
        coordinator = self._coordinator()
        if coordinator is None or coordinator.data is None:
            return []
        return [sample for sample in coordinator.data.sensors if sample.occupied]

    async def async_step_init(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        menu = self._menu_options()
        if menu == ['poll']:
            return await self.async_step_poll(user_input)
        return self.async_show_menu(step_id='init', menu_options=menu)

    async def async_step_poll(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        bounds = EXTENSION.scan_bounds(dict(self.config_entry.data))
        default_scan, min_scan = bounds or (DEFAULT_SCAN_INTERVAL, 2)
        if user_input is not None:
            options = dict(self.config_entry.options)
            options[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            options[CONF_STALE_SECONDS] = int(user_input[CONF_STALE_SECONDS])
            options[CONF_SCAN_INTERVAL] = max(options[CONF_SCAN_INTERVAL], min_scan)
            return self.async_create_entry(data=options)
        return self.async_show_form(step_id='poll', data_schema=self.add_suggested_values_to_schema(vol.Schema({vol.Required(CONF_SCAN_INTERVAL, default=default_scan): vol.All(NumberSelector(NumberSelectorConfig(min=min_scan, max=120, mode=NumberSelectorMode.BOX)), vol.Coerce(int)), vol.Required(CONF_STALE_SECONDS, default=DEFAULT_STALE_SECONDS): vol.All(NumberSelector(NumberSelectorConfig(min=30, max=86400, mode=NumberSelectorMode.BOX)), vol.Coerce(int))}), self.config_entry.options))

    async def async_step_add_library_device(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        try:
            devices = library_devices()
        except LibraryError:
            return self.async_abort(reason='library_unavailable')
        if user_input is not None:
            self._library_device = library_device(user_input['device'])
            if self._library_device is not None:
                return await self.async_step_library_entries()
        return self.async_show_form(step_id='add_library_device', data_schema=vol.Schema({vol.Required('device'): SelectSelector(SelectSelectorConfig(options=[SelectOptionDict(value=device['id'], label=device_label(device)) for device in devices], mode=SelectSelectorMode.DROPDOWN, sort=True))}))

    def _suggested_slave(self, device: dict[str, Any]) -> int:
        used = {int(mapping.get(CONF_SLAVE, 1)) for mapping in self.config_entry.options.get(CONF_REMOTE_MAPS, [])}
        used.add(int(self.config_entry.data.get(CONF_UNIT_ID, DEFAULT_UNIT_ID)))
        factory = factory_slave_address(device)
        if factory not in used:
            return factory
        return next((n for n in range(1, 248) if n not in used), factory)

    async def async_step_library_entries(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        device = self._library_device
        if device is None:
            return await self.async_step_init()
        if user_input is not None:
            self._library_slave = int(user_input[CONF_SLAVE])
            chosen = list(user_input.get('entries', []))
            mappings = mappings_for_device(device, self._library_slave, chosen, wired=not EXTENSION.is_remote(self.config_entry.data))
            options = dict(self.config_entry.options)
            maps = list(options.get(CONF_REMOTE_MAPS, []))
            known = {str(existing.get(CONF_MAPPING_ID)) for existing in maps}
            for mapping in mappings:
                try:
                    stored = validate_mapping(mapping)
                except ValueError:
                    continue
                if stored[CONF_MAPPING_ID] in known:
                    continue
                maps.append(stored)
                known.add(stored[CONF_MAPPING_ID])
            options[CONF_REMOTE_MAPS] = maps
            self._library_device = None
            return self.async_create_entry(data=options)
        conflict = bus_conflict(device, dict(self.config_entry.data))
        suggested = self._suggested_slave(device)
        factory = factory_slave_address(device)
        address_note = f'It ships at address {factory}.' if suggested == factory else f'It ships at address {factory}, but that one is already in use on this bus, so {suggested} is suggested instead — re-address the device to match before wiring it in.'
        return self.async_show_form(step_id='library_entries', data_schema=vol.Schema({vol.Required(CONF_SLAVE, default=suggested): vol.All(vol.Coerce(int), vol.Range(min=1, max=247)), vol.Required('entries', default=default_entry_ids(device)): SelectSelector(SelectSelectorConfig(options=[SelectOptionDict(value=entry['entry_id'], label=entry_label(entry)) for entry in device['entries']], mode=SelectSelectorMode.LIST, multiple=True))}), description_placeholders={'device': device_label(device), 'address_note': address_note, 'source': device['source'], 'notes': conflict or device['description']})

    async def async_step_add_sensor(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_add_map(MAP_PLATFORM_SENSOR, user_input)

    async def async_step_add_switch(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_add_map(MAP_PLATFORM_SWITCH, user_input)

    async def async_step_add_number(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        return await self._async_add_map(MAP_PLATFORM_NUMBER, user_input)

    async def _async_add_map(self, platform: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            mapping = {CONF_MAPPING_ID: secrets.token_hex(4), CONF_PLATFORM: platform, CONF_NAME: user_input.get(CONF_NAME, ''), CONF_SLAVE: user_input[CONF_SLAVE], CONF_ADDRESS: user_input[CONF_ADDRESS], CONF_INPUT_TYPE: user_input.get(CONF_INPUT_TYPE, CALL_TYPE_REGISTER_HOLDING), CONF_DATA_TYPE: user_input.get(CONF_DATA_TYPE, DataType.UINT16), CONF_WORD_ORDER: user_input.get(CONF_WORD_ORDER, WORD_ORDER_BE), CONF_SCALE: user_input.get(CONF_SCALE, 1), CONF_PRECISION: user_input.get(CONF_PRECISION, 0), CONF_WRITE_TYPE: user_input.get(CONF_WRITE_TYPE, CALL_TYPE_COIL), 'state_on': user_input.get('state_on', 1), 'state_off': user_input.get('state_off', 0), CONF_MIN: user_input.get(CONF_MIN), CONF_MAX: user_input.get(CONF_MAX), CONF_STEP: user_input.get(CONF_STEP, 1), CONF_MAP_TRANSPORT: MAP_TRANSPORT_OTHER if EXTENSION.is_remote(self.config_entry.data) else MAP_TRANSPORT_WIRED}
            try:
                stored = validate_mapping(mapping)
            except ValueError:
                errors['base'] = 'invalid_mapping'
            else:
                options = dict(self.config_entry.options)
                maps = list(options.get(CONF_REMOTE_MAPS, []))
                maps.append(stored)
                options[CONF_REMOTE_MAPS] = maps
                return self.async_create_entry(data=options)
        return self.async_show_form(step_id=f'add_{platform}', data_schema=_mapping_schema(platform), errors=errors)

    async def async_step_remove_map(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        maps = list(self.config_entry.options.get(CONF_REMOTE_MAPS, []))
        choices = [{'value': item.get(CONF_MAPPING_ID), 'label': f'{item.get(CONF_NAME, item.get(CONF_MAPPING_ID))} ({item.get(CONF_MAPPING_ID)})'} for item in maps if item.get(CONF_MAPPING_ID)]
        if user_input is not None:
            remove_id = user_input.get(CONF_MAPPING_ID)
            options = dict(self.config_entry.options)
            options[CONF_REMOTE_MAPS] = [item for item in maps if item.get(CONF_MAPPING_ID) != remove_id]
            return self.async_create_entry(data=options)
        return self.async_show_form(step_id='remove_map', data_schema=vol.Schema({vol.Required(CONF_MAPPING_ID): SelectSelector(SelectSelectorConfig(options=choices, mode=SelectSelectorMode.DROPDOWN))}))

    async def async_step_link_sensor(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            raw = str(user_input[CONF_SENSOR_SERIAL]).strip().upper()
            serial = _parse_sensor_serial(raw)
            if serial is None:
                errors[CONF_SENSOR_SERIAL] = 'bad_sensor_serial'
            else:
                coordinator = self._coordinator()
                try:
                    if coordinator is None:
                        raise HomeAssistantError('The Controller is not loaded')
                    await coordinator.async_apply(lambda: coordinator.controller.async_link_sensor(serial))
                except Exception as err:
                    errors['base'] = 'link_refused'
                    placeholders['error'] = str(err)
                else:
                    return self.async_abort(reason='sensor_linked', description_placeholders={'serial': f'{serial:08X}'})
        return self.async_show_form(step_id='link_sensor', data_schema=vol.Schema({vol.Required(CONF_SENSOR_SERIAL): TextSelector()}), errors=errors, description_placeholders=placeholders)

    async def async_step_unlink_sensor(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        linked = self._linked_sensors()
        if not linked:
            return self.async_abort(reason='no_linked_sensors')
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            serial = int(user_input[CONF_SENSOR_SERIAL], 16)
            coordinator = self._coordinator()
            try:
                if coordinator is None:
                    raise HomeAssistantError('The Controller is not loaded')
                await coordinator.async_apply(lambda: coordinator.controller.async_unlink_sensor(serial))
            except Exception as err:
                errors['base'] = 'link_refused'
                placeholders['error'] = str(err)
            else:
                return self.async_abort(reason='sensor_unlinked', description_placeholders={'serial': f'{serial:08X}'})
        choices = {sample.serial_label: f'{sample.product_name} {sample.serial_label}' + (' (waiting for advertisement)' if sample.pending else '') for sample in linked}
        return self.async_show_form(step_id='unlink_sensor', data_schema=vol.Schema({vol.Required(CONF_SENSOR_SERIAL): vol.In(choices)}), errors=errors, description_placeholders=placeholders)

def _mapping_schema(platform: str) -> vol.Schema:
    fields: dict[Any, Any] = {vol.Optional(CONF_NAME, default=''): TextSelector(), vol.Required(CONF_SLAVE, default=1): vol.All(NumberSelector(NumberSelectorConfig(min=1, max=247, mode=NumberSelectorMode.BOX)), vol.Coerce(int)), vol.Required(CONF_ADDRESS, default=0): vol.All(NumberSelector(NumberSelectorConfig(min=0, max=65535, mode=NumberSelectorMode.BOX)), vol.Coerce(int))}
    if platform == MAP_PLATFORM_SENSOR:
        fields[vol.Required(CONF_INPUT_TYPE, default=CALL_TYPE_REGISTER_HOLDING)] = SelectSelector(SelectSelectorConfig(options=[CALL_TYPE_REGISTER_HOLDING, CALL_TYPE_REGISTER_INPUT, CALL_TYPE_COIL, CALL_TYPE_DISCRETE], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required(CONF_DATA_TYPE, default=DataType.UINT16)] = SelectSelector(SelectSelectorConfig(options=[DataType.UINT16, DataType.INT16, DataType.UINT32, DataType.INT32, DataType.FLOAT32], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required(CONF_WORD_ORDER, default=WORD_ORDER_BE)] = SelectSelector(SelectSelectorConfig(options=[WORD_ORDER_BE, WORD_ORDER_LE], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required(CONF_SCALE, default=1)] = vol.Coerce(float)
        fields[vol.Required(CONF_PRECISION, default=0)] = vol.All(vol.Coerce(int), vol.Range(min=0, max=6))
    elif platform == MAP_PLATFORM_SWITCH:
        fields[vol.Required(CONF_WRITE_TYPE, default=CALL_TYPE_COIL)] = SelectSelector(SelectSelectorConfig(options=[CALL_TYPE_COIL, CALL_TYPE_REGISTER_HOLDING], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required(CONF_INPUT_TYPE, default=CALL_TYPE_COIL)] = SelectSelector(SelectSelectorConfig(options=[CALL_TYPE_COIL, CALL_TYPE_DISCRETE, CALL_TYPE_REGISTER_HOLDING, CALL_TYPE_REGISTER_INPUT], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required('state_on', default=1)] = vol.Coerce(int)
        fields[vol.Required('state_off', default=0)] = vol.Coerce(int)
    else:
        fields[vol.Required(CONF_INPUT_TYPE, default=CALL_TYPE_REGISTER_HOLDING)] = vol.In([CALL_TYPE_REGISTER_HOLDING])
        fields[vol.Required(CONF_DATA_TYPE, default=DataType.UINT16)] = SelectSelector(SelectSelectorConfig(options=[DataType.UINT16, DataType.INT16], mode=SelectSelectorMode.DROPDOWN))
        fields[vol.Required(CONF_MIN, default=0)] = vol.Coerce(int)
        fields[vol.Required(CONF_MAX, default=65535)] = vol.Coerce(int)
        fields[vol.Required(CONF_STEP, default=1)] = vol.All(vol.Coerce(int), vol.Range(min=1))
    return vol.Schema(fields)
