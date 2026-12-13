"""Binary sensors for the OpenTherm Thermostat integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import RuntimeData
from .entity import OpenThermThermostatEntity


@dataclass(frozen=True)
class BinarySensorSpec:
    key: str
    name: str
    value: Callable[[RuntimeData], bool]
    device_class: BinarySensorDeviceClass | None = None
    icon: str | None = None


BINARY_SENSOR_SPECS = (
    BinarySensorSpec(
        "demand",
        "Heat demand",
        lambda r: bool(r.last_result and r.last_result.demand),
        BinarySensorDeviceClass.HEAT,
        "mdi:fire",
    ),
    BinarySensorSpec(
        "window_open",
        "Window open",
        lambda r: bool((r.coordinator.data or {}).get("window")),
        BinarySensorDeviceClass.WINDOW,
        "mdi:window-open-variant",
    ),
    BinarySensorSpec(
        "dhw_active",
        "DHW active",
        lambda r: bool((r.coordinator.data or {}).get("dhw")),
        BinarySensorDeviceClass.HEAT,
        "mdi:water-boiler",
    ),
    BinarySensorSpec(
        "boiler_fault",
        "Boiler fault",
        lambda r: bool((r.coordinator.data or {}).get("fault")),
        BinarySensorDeviceClass.PROBLEM,
        "mdi:alert-circle",
    ),
)


class ThermostatBinarySensor(OpenThermThermostatEntity, BinarySensorEntity):
    def __init__(self, runtime: RuntimeData, spec: BinarySensorSpec) -> None:
        super().__init__(runtime, spec.key)
        self.spec = spec
        self._attr_name = spec.name
        self._attr_device_class = spec.device_class
        self._attr_icon = spec.icon

    @property
    def is_on(self) -> bool:
        return self.spec.value(self.runtime)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [ThermostatBinarySensor(runtime, spec) for spec in BINARY_SENSOR_SPECS]
    )
