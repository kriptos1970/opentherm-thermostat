"""Base entity for the OpenTherm Thermostat integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import RuntimeData, ThermostatCoordinator


class OpenThermThermostatEntity(CoordinatorEntity[ThermostatCoordinator]):
    """Base class for all entities of one config entry."""

    _attr_has_entity_name = True

    def __init__(self, runtime: RuntimeData, key: str) -> None:
        super().__init__(runtime.coordinator)
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name="OpenTherm Thermostat",
            manufacturer="OpenTherm Thermostat",
            model="Software thermostat",
        )

    @property
    def available(self) -> bool:
        return True
