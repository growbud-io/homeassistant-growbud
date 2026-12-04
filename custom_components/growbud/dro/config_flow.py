from __future__ import annotations
from typing import Any
import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
from ..const import CONF_KIND, KIND_BLE_SENSOR
from .advertisement import AdvertisementError, DroAdvertisement, decode
from .const import COMPANY_ID, CONF_SERIAL

def _parse(service_info: BluetoothServiceInfoBleak) -> DroAdvertisement | None:
    raw = service_info.manufacturer_data.get(COMPANY_ID)
    if raw is None:
        return None
    try:
        return decode(raw)
    except AdvertisementError:
        return None

class DroFlowMixin(ConfigFlow):
    _discovered: dict[str, DroAdvertisement]
    _pending: DroAdvertisement | None = None

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        advertisement = _parse(discovery_info)
        if advertisement is None:
            return self.async_abort(reason='not_supported')
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._pending = advertisement
        self.context['title_placeholders'] = {'name': f'{advertisement.model} {advertisement.serial}'}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        assert self._pending is not None
        advertisement = self._pending
        if user_input is not None:
            return self._create(advertisement)
        self._set_confirm_only()
        return self.async_show_form(step_id='confirm', description_placeholders={'model': advertisement.model, 'serial': advertisement.serial, 'firmware': advertisement.firmware})

    async def async_step_ble_sensor(self, user_input: dict[str, Any] | None=None) -> ConfigFlowResult:
        if not hasattr(self, '_discovered'):
            self._discovered = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._create(self._discovered[address])
        current = self._async_current_ids()
        for service_info in async_discovered_service_info(self.hass, False):
            if service_info.address in current:
                continue
            if (advertisement := _parse(service_info)) is not None:
                self._discovered[service_info.address] = advertisement
        if not self._discovered:
            return self.async_abort(reason='no_devices_found')
        return self.async_show_form(step_id='ble_sensor', data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In({address: f'{advertisement.model} {advertisement.serial}' for address, advertisement in self._discovered.items()})}))

    def _create(self, advertisement: DroAdvertisement) -> ConfigFlowResult:
        return self.async_create_entry(title=f'{advertisement.model} {advertisement.serial}', data={CONF_KIND: KIND_BLE_SENSOR, CONF_ADDRESS: self.unique_id, CONF_SERIAL: advertisement.serial})
