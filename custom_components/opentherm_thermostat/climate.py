"""Climate entity for the OpenTherm Thermostat integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature

from .const import (
    DOMAIN,
    MODE_ACTIVE,
    MODE_OFF,
    PRESETS,
    TARGET_MAX,
    TARGET_MIN,
)
from .entity import OpenThermThermostatEntity


class _ClimateTemperatureCompat:
    """Expose native temperatures on Home Assistant versions before 2026.12."""

    if not hasattr(ClimateEntity, "native_current_temperature"):
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

        @property
        def current_temperature(self) -> float | None:
            return self.native_current_temperature

        @property
        def target_temperature(self) -> float | None:
            return self.native_target_temperature


class OpenThermThermostatClimate(
    OpenThermThermostatEntity, _ClimateTemperatureCompat, ClimateEntity
):
    """The modulating thermostat exposed to Home Assistant."""

    _attr_name = None
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )
    _attr_preset_modes = list(PRESETS)
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.1
    _attr_min_temp = TARGET_MIN
    _attr_max_temp = TARGET_MAX
    _attr_icon = "mdi:radiator"

    @property
    def native_current_temperature(self) -> float | None:
        result = self.runtime.last_result
        return None if result is None else result.room_temperature

    @property
    def native_target_temperature(self) -> float | None:
        return self.runtime.current_target

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.OFF if self.runtime.runtime_mode == MODE_OFF else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction:
        if self.runtime.runtime_mode == MODE_OFF:
            return HVACAction.OFF
        result = self.runtime.last_result
        if result is not None and result.demand and result.flow_setpoint > 0:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def preset_mode(self) -> str:
        return self.runtime.preset

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self.runtime.last_result
        data = self.coordinator.data or {}
        attributes: dict[str, Any] = {
            "runtime_mode": self.runtime.runtime_mode,
            "control_mode": self.runtime.control_mode,
            "gate_mode": self.runtime.gate_mode,
            "gate_open": data.get("gate"),
            "demand": data.get("result").demand if data.get("result") else None,
            "flow_setpoint": data.get("result").flow_setpoint if data.get("result") else None,
            "curve_setpoint": data.get("result").curve_setpoint if data.get("result") else None,
            "pid_correction": data.get("result").pid_correction if data.get("result") else None,
            "error": data.get("result").error if data.get("result") else None,
            "outdoor_temperature": data.get("outdoor"),
            "modulation": data.get("modulation"),
            "last_error": self.runtime.last_error,
        }
        if result is not None and result.terms is not None:
            attributes["integral"] = result.terms.integral
            attributes["p_term"] = result.terms.p
            attributes["i_term"] = result.terms.i
            attributes["d_term"] = result.terms.d
        return attributes

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        if (
            self.runtime.gate_mode == "supervisory"
            and self.runtime.target_entity
            and self.hass.services.has_service("climate", "set_temperature")
        ):
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {
                    "entity_id": self.runtime.target_entity,
                    "temperature": float(temperature),
                },
                blocking=True,
            )
            await self.runtime.coordinator.async_request_refresh()
            return
        await self.runtime.async_set_target(float(temperature))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.runtime.async_set_runtime_mode(MODE_OFF)
        else:
            await self.runtime.async_set_runtime_mode(MODE_ACTIVE)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.runtime.async_set_preset(preset_mode)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OpenThermThermostatClimate(runtime, "climate")])
