"""The OpenTherm Thermostat integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    MODES,
    SERVICE_AUTOTUNE,
    SERVICE_RELEASE,
    SERVICE_RESET_PID,
    SERVICE_SET_CONTROL_MODE,
    SERVICE_SET_MANUAL_FLOW,
    SERVICE_SET_RUNTIME_MODE,
)
from .coordinator import RuntimeData

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = [
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
]

SERVICE_SET_RUNTIME_MODE_SCHEMA = vol.Schema(
    {
        vol.Required("mode"): vol.In(MODES),
        vol.Optional("entry_id"): cv.string,
    }
)
SERVICE_SET_CONTROL_MODE_SCHEMA = vol.Schema(
    {
        vol.Required("mode"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)
SERVICE_RESET_PID_SCHEMA = vol.Schema({vol.Optional("entry_id"): cv.string})
SERVICE_SET_MANUAL_FLOW_SCHEMA = vol.Schema(
    {
        vol.Required("flow"): vol.Coerce(float),
        vol.Optional("entry_id"): cv.string,
    }
)
SERVICE_AUTOTUNE_SCHEMA = vol.Schema(
    {
        vol.Required("action"): vol.In(["analyze", "apply"]),
        vol.Optional("kp"): vol.Coerce(float),
        vol.Optional("ki"): vol.Coerce(float),
        vol.Optional("entry_id"): cv.string,
    }
)
SERVICE_RELEASE_SCHEMA = vol.Schema({vol.Optional("entry_id"): cv.string})


def _runtimes(hass: HomeAssistant, call: ServiceCall) -> list[RuntimeData]:
    entries: dict[str, RuntimeData] = hass.data.get(DOMAIN, {})
    entry_id = call.data.get("entry_id")
    if entry_id:
        runtime = entries.get(entry_id)
        if runtime is None:
            raise HomeAssistantError(f"Unknown config entry: {entry_id}")
        return [runtime]
    if not entries:
        raise HomeAssistantError("OpenTherm Thermostat is not configured")
    return list(entries.values())


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})

    async def _set_runtime_mode(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            await runtime.async_set_runtime_mode(call.data["mode"])

    async def _set_control_mode(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            await runtime.async_set_control_mode(call.data["mode"])

    async def _reset_pid(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            await runtime.async_reset_pid()

    async def _set_manual_flow(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            await runtime.async_set_manual_flow(call.data["flow"])

    async def _autotune(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            if call.data["action"] == "analyze":
                await runtime.async_autotune_analyze()
            else:
                await runtime.async_autotune_apply(
                    kp=call.data.get("kp"), ki=call.data.get("ki")
                )

    async def _release(call: ServiceCall) -> None:
        for runtime in _runtimes(hass, call):
            await runtime.async_release(force=True)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_RUNTIME_MODE,
        _set_runtime_mode,
        schema=SERVICE_SET_RUNTIME_MODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CONTROL_MODE,
        _set_control_mode,
        schema=SERVICE_SET_CONTROL_MODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_RESET_PID, _reset_pid, schema=SERVICE_RESET_PID_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_MANUAL_FLOW,
        _set_manual_flow,
        schema=SERVICE_SET_MANUAL_FLOW_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_AUTOTUNE, _autotune, schema=SERVICE_AUTOTUNE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_RELEASE, _release, schema=SERVICE_RELEASE_SCHEMA
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime = RuntimeData(hass, entry)
    await runtime.async_setup()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime: RuntimeData | None = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if runtime is not None:
        await runtime.async_unload()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
