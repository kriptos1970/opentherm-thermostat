"""Buttons for the OpenTherm Thermostat integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import OpenThermThermostatEntity


class AutotuneButton(OpenThermThermostatEntity, ButtonEntity):
    """Analyse the sample buffer and store a tuning suggestion."""

    _attr_name = "Autotune analyze"
    _attr_icon = "mdi:auto-fix"

    async def async_press(self) -> None:
        try:
            await self.runtime.async_autotune_analyze()
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err


class ReleaseButton(OpenThermThermostatEntity, ButtonEntity):
    """Release the control setpoint immediately (CS=0)."""

    _attr_name = "Release control setpoint"
    _attr_icon = "mdi:pipe-valve"

    async def async_press(self) -> None:
        await self.runtime.async_release(force=True)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            AutotuneButton(runtime, "autotune_analyze"),
            ReleaseButton(runtime, "release"),
        ]
    )
