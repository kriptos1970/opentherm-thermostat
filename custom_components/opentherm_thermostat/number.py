"""Number entities for tuning the thermostat."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import RoomSettings
from .entity import OpenThermThermostatEntity


@dataclass(frozen=True)
class NumberSpec:
    key: str
    name: str
    attr: str
    minimum: float
    maximum: float
    step: float
    unit: str | None = None
    mode: NumberMode = NumberMode.BOX
    icon: str | None = None


NUMBER_SPECS = (
    NumberSpec("kp", "Kp", "kp", 0.0, 10.0, 0.1, icon="mdi:tune"),
    NumberSpec("ki", "Ki", "ki", 0.0, 0.5, 0.001, icon="mdi:tune"),
    NumberSpec("kd", "Kd", "kd", 0.0, 10.0, 0.1, icon="mdi:tune"),
    NumberSpec("slope", "Curve slope", "slope", 0.0, 5.0, 0.1, icon="mdi:chart-line"),
    NumberSpec(
        "offset",
        "Curve offset",
        "offset",
        0.0,
        60.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        icon="mdi:arrow-up-down",
    ),
    NumberSpec(
        "flow_min",
        "Flow minimum",
        "flow_min",
        20.0,
        60.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.SLIDER,
        icon="mdi:arrow-down-bold",
    ),
    NumberSpec(
        "flow_max",
        "Flow maximum",
        "flow_max",
        30.0,
        75.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        NumberMode.SLIDER,
        icon="mdi:arrow-up-bold",
    ),
    NumberSpec(
        "comfort_band",
        "Comfort band",
        "comfort_band",
        0.1,
        2.0,
        0.1,
        UnitOfTemperature.CELSIUS,
        icon="mdi:thermometer-lines",
    ),
    NumberSpec(
        "ramp_tau",
        "Ramp time constant",
        "ramp_tau",
        1.0,
        120.0,
        1.0,
        "min",
        icon="mdi:timer-sand",
    ),
    NumberSpec(
        "ramp_max_rate",
        "Ramp maximum rate",
        "ramp_max_rate",
        0.1,
        5.0,
        0.1,
        "°C/min",
        icon="mdi:speedometer",
    ),
    NumberSpec(
        "window_penalty",
        "Window penalty",
        "window_penalty",
        0.0,
        20.0,
        1.0,
        UnitOfTemperature.CELSIUS,
        icon="mdi:window-open-variant",
    ),
    NumberSpec(
        "manual_flow",
        "Manual flow",
        "manual_flow",
        20.0,
        75.0,
        0.5,
        UnitOfTemperature.CELSIUS,
        icon="mdi:water-thermometer",
    ),
    NumberSpec(
        "max_modulation",
        "Maximum modulation",
        "max_modulation",
        -1.0,
        100.0,
        1.0,
        "%",
        icon="mdi:percent",
    ),
)


class ThermostatNumber(OpenThermThermostatEntity, NumberEntity):
    """A tuning parameter backed by RuntimeData."""

    def __init__(self, runtime, spec: NumberSpec) -> None:
        super().__init__(runtime, spec.key)
        self.spec = spec
        self._attr_name = spec.name
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_mode = spec.mode
        self._attr_icon = spec.icon

    @property
    def native_value(self) -> float:
        return float(getattr(self.runtime, self.spec.attr))

    async def async_set_native_value(self, value: float) -> None:
        if self.spec.attr == "max_modulation":
            await self.runtime.async_set_param(self.spec.attr, int(round(value)))
        else:
            await self.runtime.async_set_param(self.spec.attr, float(value))


class RoomWeightNumber(OpenThermThermostatEntity, NumberEntity):
    """Per-room weight in the weighted room average."""

    _attr_native_min_value = 0.0
    _attr_native_max_value = 5.0
    _attr_native_step = 0.1
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:scale-balance"

    def __init__(self, runtime, room: RoomSettings) -> None:
        super().__init__(runtime, f"room_{room.entity_id}_weight")
        self.room = room
        self._attr_name = f"{room.name} weight"

    @property
    def native_value(self) -> float:
        return self.room.weight

    async def async_set_native_value(self, value: float) -> None:
        await self.runtime.async_set_room_weight(self.room.entity_id, float(value))


class RoomOffsetNumber(OpenThermThermostatEntity, NumberEntity):
    """Per-room target offset."""

    _attr_native_min_value = -3.0
    _attr_native_max_value = 3.0
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:plus-minus-variant"

    def __init__(self, runtime, room: RoomSettings) -> None:
        super().__init__(runtime, f"room_{room.entity_id}_offset")
        self.room = room
        self._attr_name = f"{room.name} offset"

    @property
    def native_value(self) -> float:
        return self.room.offset

    async def async_set_native_value(self, value: float) -> None:
        await self.runtime.async_set_room_offset(self.room.entity_id, float(value))


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    entities: list[NumberEntity] = [
        ThermostatNumber(runtime, spec) for spec in NUMBER_SPECS
    ]
    for room in runtime.rooms:
        entities.append(RoomWeightNumber(runtime, room))
        entities.append(RoomOffsetNumber(runtime, room))
    async_add_entities(entities)
