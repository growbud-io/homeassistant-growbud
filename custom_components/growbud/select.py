from __future__ import annotations
from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from .const import CHANNEL_COUNT, DEVICE_TYPE_NAMES, GROW_MEDIA, INPUT_KIND_NONE, MEDIUM_UNSET, ChannelState, DeviceType, InputKind, is_ble_sensor
from .coordinator import GrowbudConfigEntry, GrowbudCoordinator
from .entity import GrowbudChannelEntity, GrowbudDroEntity, live_is_on
from .protocol import DroSnapshot, needs_dc_ack
_TYPE_ORDER = (DeviceType.UNCONFIGURED, DeviceType.DC_PULSE_VALVE, DeviceType.SOLENOID_VALVE, DeviceType.RELAY, DeviceType.PUMP, DeviceType.FAN, DeviceType.LIGHT)
_ACK_SUFFIX = '_dc_ack'
_KIND_ORDER = (InputKind.NONE, InputKind.VOLTAGE, InputKind.CURRENT_4_20, InputKind.PULSE)
_DC_WARNING = 'Continuous DC drive holds current and can burn a latching solenoid. Choose the acknowledge option only if this load is meant to stay powered.'

def _type_option(device_type: int, ack: bool) -> str:
    if ack:
        return f'{int(device_type)}{_ACK_SUFFIX}'
    return str(int(device_type))

def _parse_type_option(option: str) -> tuple[int, bool]:
    ack = option.endswith(_ACK_SUFFIX)
    raw = option[:-len(_ACK_SUFFIX)] if ack else option
    return (int(raw), ack)

async def async_setup_entry(hass: HomeAssistant, entry: GrowbudConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    if is_ble_sensor(dict(entry.data)):
        from .dro import select as dro_select
        await dro_select.async_setup_entry(hass, entry, async_add_entities)
        return
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    for index in range(CHANNEL_COUNT):
        entities.append(EquipmentSelect(coordinator, index))
        entities.append(InputKindSelect(coordinator, index))
    known_serials = {sample.serial for sample in coordinator.data.sensors if sample.occupied}
    entities.extend((GrowMediumSelect(coordinator, sample) for sample in coordinator.data.sensors if sample.occupied))
    async_add_entities(entities)

    def _add_new_media() -> None:
        new: list[SelectEntity] = []
        for sample in coordinator.data.sensors:
            if sample.occupied and sample.serial not in known_serials:
                known_serials.add(sample.serial)
                new.append(GrowMediumSelect(coordinator, sample))
        if new:
            async_add_entities(new)
    entry.async_on_unload(coordinator.async_add_listener(_add_new_media))

class EquipmentSelect(GrowbudChannelEntity, SelectEntity):
    _attr_translation_key = 'equipment'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'equipment')

    def _ack_required_for(self, device_type: int) -> bool:
        return needs_dc_ack(device_type, self.snapshot.rail_is_dc, self.snapshot.dc_ack)

    @property
    def options(self) -> list[str]:
        options: list[str] = []
        for device_type in _TYPE_ORDER:
            if self._ack_required_for(int(device_type)):
                options.append(_type_option(int(device_type), True))
            else:
                options.append(_type_option(int(device_type), False))
        current = str(int(self.channel.device_type))
        if current not in options:
            options.insert(0, current)
        return options

    @property
    def current_option(self) -> str:
        return str(int(self.channel.device_type))

    @property
    def extra_state_attributes(self) -> dict[str, str | bool]:
        labels = {}
        for option in self.options:
            device_type, ack = _parse_type_option(option)
            name = DEVICE_TYPE_NAMES.get(device_type, option)
            if ack:
                labels[option] = f'{name} (acknowledge continuous DC drive)'
            else:
                labels[option] = name
        attrs: dict[str, str | bool] = {'option_labels': str(labels)}
        if self.snapshot.rail_is_dc and (not self.snapshot.dc_ack):
            attrs['dc_drive_warning'] = _DC_WARNING
        attrs['controller_dc_ack'] = self.snapshot.dc_ack
        return attrs

    async def async_select_option(self, option: str) -> None:
        device_type, ack = _parse_type_option(option)
        if self._ack_required_for(device_type) and (not ack):
            raise HomeAssistantError(_DC_WARNING)
        ch = self.channel
        if device_type != ch.device_type and ch.device_type != DeviceType.UNCONFIGURED and (ch.state == ChannelState.UNKNOWN or live_is_on(ch.state) is True):
            raise HomeAssistantError('Turn this output off before changing equipment type')
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_device_type(self._channel, device_type, dc_ack=ack))

class InputKindSelect(GrowbudChannelEntity, SelectEntity):
    _attr_translation_key = 'input_kind'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, channel: int) -> None:
        super().__init__(coordinator, channel, 'input_kind')

    @property
    def options(self) -> list[str]:
        return [str(int(kind) if kind != InputKind.NONE else 'none') for kind in _KIND_ORDER]

    @property
    def current_option(self) -> str:
        kind = self.channel.input_kind
        if kind == INPUT_KIND_NONE:
            return 'none'
        return str(kind)

    async def async_select_option(self, option: str) -> None:
        kind = INPUT_KIND_NONE if option == 'none' else int(option)
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_input_kind(self._channel, kind))

class GrowMediumSelect(GrowbudDroEntity, SelectEntity):
    _attr_translation_key = 'grow_medium'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: GrowbudCoordinator, sample: DroSnapshot) -> None:
        super().__init__(coordinator, sample.slot, 'grow_medium', sample.serial)

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.dro is not None and self.coordinator.controller.cal_supported

    @property
    def current_option(self) -> str | None:
        cal = self.cal
        if cal is None:
            return None
        return cal.medium_name

    @property
    def options(self) -> list[str]:
        cal = self.cal
        if cal is None:
            return []
        options = [name for value, name in GROW_MEDIA.items() if cal.supports_medium(value)]
        if cal.medium_name is not None and cal.medium_name not in options:
            options.append(cal.medium_name)
        return options

    async def async_select_option(self, option: str) -> None:
        medium = MEDIUM_UNSET
        for value, name in GROW_MEDIA.items():
            if name == option:
                medium = value
                break
        else:
            raise HomeAssistantError(f'Unknown substrate {option}')
        cal = self.cal
        if cal is None or not cal.supports_medium(medium):
            raise HomeAssistantError(f'{option} calibration is not stored on this sensor')
        sample = self.dro
        if sample is None:
            raise HomeAssistantError('That sensor is no longer linked')
        slot = sample.slot
        await self.coordinator.async_apply(lambda: self.coordinator.controller.async_set_medium(slot, medium))
