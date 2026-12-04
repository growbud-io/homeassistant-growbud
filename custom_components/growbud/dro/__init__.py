from __future__ import annotations
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from .const import CONF_SERIAL
from .coordinator import DroBleCoordinator, GrowbudDroConfigEntry
PLATFORMS: list[Platform] = [Platform.SELECT, Platform.SENSOR]

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudDroConfigEntry) -> bool:
    address: str = entry.data[CONF_ADDRESS]
    if not bluetooth_available(hass):
        raise ConfigEntryNotReady('No Bluetooth adapter is available to Home Assistant')
    coordinator = DroBleCoordinator(hass, address, entry.data[CONF_SERIAL])
    coordinator.async_start(entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True

def bluetooth_available(hass: HomeAssistant) -> bool:
    from homeassistant.components import bluetooth
    return bool(bluetooth.async_scanner_count(hass, connectable=False))

async def async_unload_entry(hass: HomeAssistant, entry: GrowbudDroConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
