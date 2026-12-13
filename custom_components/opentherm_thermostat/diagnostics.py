"""Diagnostics support for the OpenTherm Thermostat integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime = hass.data[DOMAIN][entry.entry_id]
    result = runtime.last_result
    suggestion = runtime.autotune_suggestion

    return {
        "entry": {
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "runtime": {
            "runtime_mode": runtime.runtime_mode,
            "control_mode": runtime.control_mode,
            "gate_mode": runtime.gate_mode,
            "base_target": runtime.base_target,
            "preset": runtime.preset,
            "manual_flow": runtime.manual_flow,
            "kp": runtime.kp,
            "ki": runtime.ki,
            "kd": runtime.kd,
            "slope": runtime.slope,
            "offset": runtime.offset,
            "flow_min": runtime.flow_min,
            "flow_max": runtime.flow_max,
            "comfort_band": runtime.comfort_band,
            "ramp_tau": runtime.ramp_tau,
            "ramp_max_rate": runtime.ramp_max_rate,
            "window_penalty": runtime.window_penalty,
            "max_modulation": runtime.max_modulation,
            "rooms": [
                {
                    "entity_id": room.entity_id,
                    "name": room.name,
                    "weight": room.weight,
                    "offset": room.offset,
                }
                for room in runtime.rooms
            ],
            "last_error": runtime.last_error,
            "sample_count": len(runtime.samples),
        },
        "controller": runtime.controller.export_state(),
        "last_result": asdict(result) if result is not None else None,
        "autotune": asdict(suggestion) if suggestion is not None else None,
    }
