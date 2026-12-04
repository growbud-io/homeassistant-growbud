from __future__ import annotations
import asyncio
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from growbud_ha_core.dro import select_medium_command
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from .advertisement import AdvertisementError, DroAdvertisement, cal_generation_from_service_data, decode
from .const import CHAR_LIVE_ENV_CONTROL, COMPANY_ID, GENERATION_SERVICE_UUID, SELECT_CONFIRM_TIMEOUT, STALE_AFTER_SECONDS
_LOGGER = logging.getLogger(__name__)
_STALE_CHECK_INTERVAL = timedelta(seconds=60)
type GrowbudDroConfigEntry = ConfigEntry[DroBleCoordinator]

class DroBleCoordinator:

    def __init__(self, hass: HomeAssistant, address: str, serial: str) -> None:
        self.hass = hass
        self.address = address
        self.serial = serial
        self.data: DroAdvertisement | None = None
        self.rssi: int | None = None
        self._last_seen: float | None = None
        self._listeners: list[CALLBACK_TYPE] = []
        self._started = time.monotonic()

    @callback
    def async_start(self, entry: GrowbudDroConfigEntry) -> None:
        entry.async_on_unload(bluetooth.async_register_callback(self.hass, self._async_on_advertisement, bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=False), bluetooth.BluetoothScanningMode.PASSIVE))
        entry.async_on_unload(async_track_time_interval(self.hass, self._async_check_stale, _STALE_CHECK_INTERVAL))

    @callback
    def _async_on_advertisement(self, service_info: bluetooth.BluetoothServiceInfoBleak, change: bluetooth.BluetoothChange) -> None:
        if service_info.time < self._started:
            return
        raw = service_info.manufacturer_data.get(COMPANY_ID)
        if raw is None:
            return
        generation = service_info.service_data.get(GENERATION_SERVICE_UUID, b'')
        try:
            advertisement = decode(raw, cal_generation_from_service_data(generation))
        except AdvertisementError as err:
            _LOGGER.debug('Ignoring %s: %s', service_info.address, err)
            return
        self.data = advertisement
        self.rssi = service_info.rssi
        self._last_seen = time.monotonic()
        self._async_notify()

    @callback
    def _async_check_stale(self, _now) -> None:
        self._async_notify()

    @property
    def available(self) -> bool:
        if self._last_seen is None:
            return False
        return time.monotonic() - self._last_seen < STALE_AFTER_SECONDS

    async def async_select_medium(self, medium: str) -> None:
        command = select_medium_command(medium)
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if device is None:
            raise HomeAssistantError(f'{self.serial} is not in range of a Bluetooth adapter that can connect to it')
        changed = asyncio.Event()

        @callback
        def watch() -> None:
            advertisement = self.data
            if advertisement is not None and advertisement.grow_medium == medium:
                changed.set()
        remove = self.async_add_listener(watch)
        try:
            client = await establish_connection(BleakClientWithServiceCache, device, self.address)
            try:
                await client.write_gatt_char(CHAR_LIVE_ENV_CONTROL, command, response=True)
            except BleakError as err:
                _LOGGER.debug('%s dropped the link during select: %s', self.serial, err)
            finally:
                await client.disconnect()
            try:
                async with asyncio.timeout(SELECT_CONFIRM_TIMEOUT):
                    await changed.wait()
            except TimeoutError as err:
                raise HomeAssistantError(f'{self.serial} did not switch to {medium}. It has no calibration loaded for that medium, or it is out of range.') from err
        finally:
            remove()
        _LOGGER.info('%s switched to %s', self.serial, medium)

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> Callable[[], None]:
        self._listeners.append(update)

        @callback
        def remove() -> None:
            self._listeners.remove(update)
        return remove

    @callback
    def _async_notify(self) -> None:
        for update in self._listeners:
            update()
