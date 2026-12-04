from __future__ import annotations
import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from growbud_ha_core.library import SUPPORTED_SCHEMA, LibraryError, bus_conflict, check_library, default_entry_ids, device_label, entry_label, factory_slave_address, is_coil_switch, is_shelved, mappings_for_device
_LIBRARY_PATH = Path(__file__).parent / 'device_library.json'

def library_available() -> bool:
    return _LIBRARY_PATH.is_file()

@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    try:
        raw = json.loads(_LIBRARY_PATH.read_text(encoding='utf-8'))
    except FileNotFoundError as err:
        raise LibraryError('device_library.json is missing') from err
    except json.JSONDecodeError as err:
        raise LibraryError('device_library.json is not valid JSON') from err
    check_library(raw)
    return raw

def library_devices(*, include_shelved: bool=False) -> list[dict[str, Any]]:
    devices = list(_load()['devices'])
    if include_shelved:
        return devices
    return [d for d in devices if not is_shelved(d)]

def library_device(device_id: str) -> dict[str, Any] | None:
    for device in library_devices(include_shelved=True):
        if device['id'] == device_id:
            return device
    return None
