"""Sensor entities for the OpenTherm Thermostat integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import RuntimeData
from .entity import OpenThermThermostatEntity


@dataclass(frozen=True)
class SensorSpec:
    key: str
    name: str
    value: Callable[[RuntimeData], float | None]
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    icon: str | None = None


def _result(runtime: RuntimeData):
    return runtime.last_result


SENSOR_SPECS = (
    SensorSpec(
        "flow_setpoint",
        "Flow setpoint",
        lambda r: None if _result(r) is None else _result(r).flow_setpoint,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:water-thermometer",
    ),
    SensorSpec(
        "raw_flow",
        "Raw flow setpoint",
        lambda r: None if _result(r) is None else _result(r).raw_flow,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:water-thermometer-outline",
    ),
    SensorSpec(
        "curve_setpoint",
        "Curve setpoint",
        lambda r: None if _result(r) is None else _result(r).curve_setpoint,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:chart-bell-curve",
    ),
    SensorSpec(
        "pid_correction",
        "PID correction",
        lambda r: None if _result(r) is None else _result(r).pid_correction,
        UnitOfTemperature.CELSIUS,
        None,
        SensorStateClass.MEASUREMENT,
        "mdi:plus-minus-variant",
    ),
    SensorSpec(
        "error",
        "Room error",
        lambda r: None if _result(r) is None else _result(r).error,
        UnitOfTemperature.CELSIUS,
        None,
        SensorStateClass.MEASUREMENT,
        "mdi:thermometer-alert",
    ),
    SensorSpec(
        "room_temperature",
        "Room temperature",
        lambda r: None if _result(r) is None else _result(r).room_temperature,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:home-thermometer",
    ),
    SensorSpec(
        "integral",
        "PID integral",
        lambda r: None
        if _result(r) is None or _result(r).terms is None
        else _result(r).terms.integral,
        None,
        None,
        SensorStateClass.MEASUREMENT,
        "mdi:sigma",
    ),
    SensorSpec(
        "modulation",
        "Boiler modulation",
        lambda r: (r.coordinator.data or {}).get("modulation"),
        "%",
        None,
        SensorStateClass.MEASUREMENT,
        "mdi:percent",
    ),
    SensorSpec(
        "outdoor_temperature",
        "Outdoor temperature",
        lambda r: (r.coordinator.data or {}).get("outdoor"),
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:thermometer",
    ),
    SensorSpec(
        "target_temperature",
        "Target temperature",
        lambda r: (r.coordinator.data or {}).get("target"),
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        SensorStateClass.MEASUREMENT,
        "mdi:thermometer-check",
    ),
)


class ThermostatSensor(OpenThermThermostatEntity, SensorEntity):
    """A read-only value derived from the last control cycle."""

    def __init__(self, runtime: RuntimeData, spec: SensorSpec) -> None:
        super().__init__(runtime, spec.key)
        self.spec = spec
        self._attr_name = spec.name
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_device_class = spec.device_class
        self._attr_state_class = spec.state_class
        self._attr_icon = spec.icon

    @property
    def native_value(self) -> float | None:
        return self.spec.value(self.runtime)


class AutotuneConfidenceSensor(OpenThermThermostatEntity, SensorEntity):
    """Confidence of the latest autotune suggestion, with the proposal attached."""

    _attr_name = "Autotune confidence"
    _attr_icon = "mdi:auto-fix"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"

    @property
    def native_value(self) -> float | None:
        suggestion = self.runtime.autotune_suggestion
        return None if suggestion is None else round(suggestion.confidence * 100.0, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        suggestion = self.runtime.autotune_suggestion
        if suggestion is None:
            return {"samples": len(self.runtime.samples)}
        return {
            "suggested_kp": round(suggestion.kp, 4),
            "suggested_ki": round(suggestion.ki, 6),
            "suggested_kd": round(suggestion.kd, 4),
            "model_gain": round(suggestion.model.gain, 4),
            "model_time_constant": round(suggestion.model.time_constant, 1),
            "model_dead_time": round(suggestion.model.dead_time, 1),
            "model_r2": round(suggestion.model.r2, 4),
            "model_rmse": round(suggestion.model.rmse, 4),
            "model_samples": suggestion.model.samples,
            "warnings": list(suggestion.warnings),
            "samples": len(self.runtime.samples),
        }


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        ThermostatSensor(runtime, spec) for spec in SENSOR_SPECS
    ]
    entities.append(AutotuneConfidenceSensor(runtime, "autotune_confidence"))
    async_add_entities(entities)
