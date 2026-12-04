from __future__ import annotations
from typing import Any
from homeassistant.core import HomeAssistant
from .coordinator import GrowbudConfigEntry
from .extension import EXTENSION
from .protocol import ControllerSnapshot
_REDACT_KEYS = {'key', 'secret', *EXTENSION.redact_keys}

def _channel(ch) -> dict[str, Any]:
    return {'index': ch.index, 'state': ch.state_name, 'fault': ch.fault_name, 'level_pct': ch.level_pct, 'current_ma': ch.current_ma, 'device_type': ch.type_name, 'can_onoff': ch.can_onoff, 'can_pulse': ch.can_pulse, 'can_level': ch.can_level, 'input_kind': ch.input_kind_name, 'input_valid': ch.input_valid, 'hold_owner': ch.hold_owner_name or ch.hold_owner}

def _snapshot(snap: ControllerSnapshot) -> dict[str, Any]:
    return {'serial': snap.serial, 'protocol_version': snap.identity.protocol_version, 'fw_version': snap.fw_version_label, 'hardware_rev': snap.identity.hardware_rev, 'mode_configured': snap.mode_configured_name, 'mode_detected': snap.mode_detected_name, 'device_fault': snap.device_fault_name, 'vbus_v': snap.vbus_v, 'vboost_v': snap.vboost_v, 'board_temp_c': snap.board_temp_c, 'leak_state': snap.leak_state, 'leak_enabled': snap.leak_enabled, 'comms_loss': snap.comms_loss, 'clock_valid': snap.clock_valid, 'comms_timeout_min': snap.comms_timeout_min, 'dc_ack': snap.dc_ack, 'channels': [_channel(ch) for ch in snap.channels], 'dro_slots': [{'slot': s.slot, 'serial': s.serial, 'valid': s.valid, 'age_s': s.age_s} for s in snap.sensors if s.occupied]}

def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).lower() in _REDACT_KEYS:
                out[key] = '***'
            else:
                out[key] = _redact(item)
        return out
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value

async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: GrowbudConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    out: dict[str, Any] = {'entry': {'title': entry.title, 'unique_id': entry.unique_id, 'data': _redact(dict(entry.data)), 'options': _redact(dict(entry.options))}, 'snapshot': _snapshot(coordinator.data)}
    EXTENSION.diagnostics(entry, coordinator.data, out)
    return out
