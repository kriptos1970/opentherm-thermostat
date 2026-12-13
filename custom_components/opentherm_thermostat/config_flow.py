"""Config and options flow for the OpenTherm Thermostat integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ACTUAL_FLOW_SENSOR,
    CONF_BOILER_STATUS,
    CONF_CH_SENSOR,
    CONF_DHW_SENSOR,
    CONF_FAULT_SENSOR,
    CONF_FLAME_SENSOR,
    CONF_FLOW_SENSOR,
    CONF_GATE_MODE,
    CONF_GATEWAY_ID,
    CONF_MODULATION_SENSOR,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_RETURN_SENSOR,
    CONF_ROOMS,
    CONF_TARGET_ENTITY,
    CONF_WINDOWS,
    DEFAULT_GATEWAY_ID,
    DOMAIN,
    GATE_MODE_FULL,
    GATE_MODE_SUPERVISORY,
)

GATE_MODE_OPTIONS = [GATE_MODE_SUPERVISORY, GATE_MODE_FULL]


def _entity(domain: str | list[str], multiple: bool = False) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain=domain, multiple=multiple)
    )


def _add_optional_entity(
    fields: dict[Any, Any],
    defaults: dict[str, Any],
    key: str,
    domain: str | list[str],
    *,
    multiple: bool = False,
) -> None:
    value = defaults.get(key)
    if value not in (None, [], ""):
        fields[vol.Optional(key, default=value)] = _entity(domain, multiple)
    else:
        fields[vol.Optional(key)] = _entity(domain, multiple)


def _schema(
    defaults: dict[str, Any], *, include_rooms: bool, require_rooms: bool = True
) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(
            CONF_GATEWAY_ID, default=defaults.get(CONF_GATEWAY_ID, DEFAULT_GATEWAY_ID)
        ): str,
        vol.Required(
            CONF_GATE_MODE,
            default=defaults.get(CONF_GATE_MODE, GATE_MODE_SUPERVISORY),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(options=GATE_MODE_OPTIONS)
        ),
        vol.Required(
            CONF_OUTDOOR_TEMPERATURE, default=defaults.get(CONF_OUTDOOR_TEMPERATURE)
        ): _entity("sensor"),
    }
    _add_optional_entity(fields, defaults, CONF_TARGET_ENTITY, "climate")
    _add_optional_entity(fields, defaults, CONF_BOILER_STATUS, "binary_sensor")
    _add_optional_entity(fields, defaults, CONF_DHW_SENSOR, "binary_sensor")
    _add_optional_entity(fields, defaults, CONF_FAULT_SENSOR, "binary_sensor")
    _add_optional_entity(fields, defaults, CONF_ACTUAL_FLOW_SENSOR, "sensor")
    _add_optional_entity(fields, defaults, CONF_FLOW_SENSOR, "sensor")
    _add_optional_entity(fields, defaults, CONF_RETURN_SENSOR, "sensor")
    _add_optional_entity(fields, defaults, CONF_MODULATION_SENSOR, "sensor")
    _add_optional_entity(fields, defaults, CONF_CH_SENSOR, "binary_sensor")
    _add_optional_entity(fields, defaults, CONF_FLAME_SENSOR, "binary_sensor")
    _add_optional_entity(
        fields,
        defaults,
        CONF_WINDOWS,
        ["input_boolean", "binary_sensor"],
        multiple=True,
    )
    if include_rooms:
        room_key = (
            vol.Required(CONF_ROOMS, default=defaults.get(CONF_ROOMS, []))
            if require_rooms
            else vol.Optional(CONF_ROOMS, default=defaults.get(CONF_ROOMS, []))
        )
        fields[room_key] = _entity("sensor", multiple=True)
    return vol.Schema(fields)


class OpenThermThermostatConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one thermostat per OTGW gateway."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if not self.hass.services.has_service("opentherm_gw", "set_control_setpoint"):
            errors["base"] = "gateway_unavailable"

        if user_input is not None and not errors:
            await self.async_set_unique_id(user_input[CONF_GATEWAY_ID])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title="OpenTherm Thermostat", data=user_input
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema({}, include_rooms=True),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return OpenThermThermostatOptionsFlow()


class OpenThermThermostatOptionsFlow(config_entries.OptionsFlow):
    """Edit the source entities without touching the tuning numbers."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        defaults = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(defaults, include_rooms=True, require_rooms=False),
        )
