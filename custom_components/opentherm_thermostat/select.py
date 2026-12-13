"""Select entities for runtime and control mode."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant

from .const import CONTROL_MODES, DOMAIN, MODES
from .entity import OpenThermThermostatEntity


class RuntimeModeSelect(OpenThermThermostatEntity, SelectEntity):
    """off / shadow / active / manual."""

    _attr_name = "Runtime mode"
    _attr_icon = "mdi:state-machine"
    _attr_options = list(MODES)

    @property
    def current_option(self) -> str:
        return self.runtime.runtime_mode

    async def async_select_option(self, option: str) -> None:
        await self.runtime.async_set_runtime_mode(option)


class ControlModeSelect(OpenThermThermostatEntity, SelectEntity):
    """curve / curve_pid / pid."""

    _attr_name = "Control mode"
    _attr_icon = "mdi:tune-variant"
    _attr_options = list(CONTROL_MODES)

    @property
    def current_option(self) -> str:
        return self.runtime.control_mode

    async def async_select_option(self, option: str) -> None:
        await self.runtime.async_set_control_mode(option)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            RuntimeModeSelect(runtime, "runtime_mode"),
            ControlModeSelect(runtime, "control_mode"),
        ]
    )
