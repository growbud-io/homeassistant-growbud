from __future__ import annotations
import importlib
from typing import Any

class NoExtension:
    available = False
    errors: tuple[type[Exception], ...] = ()
    options_mixins: tuple[type, ...] = ()
    redact_keys: tuple[str, ...] = ()

    def is_remote(self, data: dict[str, Any]) -> bool:
        return False

    def snapshot_readers(self) -> list[Any]:
        return []

    def scan_bounds(self, data: dict[str, Any]) -> tuple[int, int] | None:
        return None

    async def async_unit_for_entry(self, hass: Any, entry: Any) -> tuple[Any, Any]:
        raise RuntimeError('This entry needs an extension that is not installed')

    def wired_state(self, unit: Any, serial: str | None) -> Any:
        return None

    def attach(self, coordinator: Any, state: Any) -> None:
        return None

    def after_setup(self, hass: Any, entry: Any, coordinator: Any) -> None:
        return None

    def after_unload(self, hass: Any, entry: Any, coordinator: Any) -> None:
        return None

    def check_available(self, coordinator: Any) -> None:
        return

    def maps_ready(self, coordinator: Any) -> bool:
        return False

    async def async_read_mapping(self, coordinator: Any, mapping: dict[str, Any]) -> Any:
        raise RuntimeError('This entry needs an extension that is not installed')

    async def async_write_mapping(self, coordinator: Any, mapping: dict[str, Any], value: Any) -> Any:
        raise RuntimeError('This entry needs an extension that is not installed')

    def entities(self, platform: str, coordinator: Any) -> list[Any]:
        return []

    def diagnostics(self, entry: Any, snapshot: Any, out: dict[str, Any]) -> None:
        return None

    def options_menu(self, hass: Any, entry: Any) -> list[str] | None:
        return None

    def extra_menu(self, hass: Any, entry: Any) -> list[str]:
        return []

    def error_key(self, exc: Exception) -> str | None:
        return None

    def reconfigure_defaults(self, entry: Any) -> tuple[dict[str, Any], str]:
        return (dict(entry.data), '')

def _load() -> Any:
    try:
        module = importlib.import_module(f'{__package__}.private')
    except ModuleNotFoundError as err:
        if err.name != f'{__package__}.private':
            raise
        return NoExtension()
    return module.EXTENSION
EXTENSION = _load()
