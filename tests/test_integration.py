"""Integration tests for the config flow and the control path."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.opentherm_thermostat.const import DOMAIN

DATA: dict[str, Any] = {
    "gateway_id": "otgw",
    "gate_mode": "supervisory",
    "outdoor_temperature": "sensor.outdoor",
    "boiler_status": "binary_sensor.boiler",
    "dhw_sensor": "binary_sensor.dhw",
    "rooms": ["sensor.room"],
    "windows": [],
}


async def _register_services(hass: HomeAssistant) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def handler(call) -> None:
        calls.append((call.service, dict(call.data)))

    for service in (
        "set_control_setpoint",
        "set_central_heating_ovrd",
        "set_max_modulation",
    ):
        hass.services.async_register("opentherm_gw", service, handler)
    return calls


async def _prepare_states(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.outdoor", "10.0")
    hass.states.async_set("sensor.room", "20.0")
    hass.states.async_set("binary_sensor.boiler", "on")
    hass.states.async_set("binary_sensor.dhw", "off")


async def test_config_flow_creates_entry(hass: HomeAssistant, enable_custom_integrations):
    await _register_services(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "OpenTherm Thermostat"
    assert result["data"]["gateway_id"] == "otgw"


async def test_options_flow_changes_gate_mode(
    hass: HomeAssistant, enable_custom_integrations
):
    await _register_services(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="otgw")
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "gateway_id": "otgw",
            "gate_mode": "full",
            "outdoor_temperature": "sensor.outdoor",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["gate_mode"] == "full"


async def test_shadow_mode_never_writes(
    hass: HomeAssistant, enable_custom_integrations
):
    calls = await _register_services(hass)
    await _prepare_states(hass)

    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="otgw")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert [state for state in hass.states.async_all("climate")]
    assert calls == [], calls


async def test_active_mode_writes_and_releases(
    hass: HomeAssistant, enable_custom_integrations
):
    calls = await _register_services(hass)
    await _prepare_states(hass)

    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="otgw")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        DOMAIN,
        "set_runtime_mode",
        {"mode": "active", "entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    setpoints = [
        data["temperature"]
        for service, data in calls
        if service == "set_control_setpoint"
    ]
    assert setpoints, calls
    assert setpoints[-1] > 0, calls

    await hass.services.async_call(
        DOMAIN,
        "set_runtime_mode",
        {"mode": "shadow", "entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    setpoints = [
        data["temperature"]
        for service, data in calls
        if service == "set_control_setpoint"
    ]
    assert setpoints[-1] == 0, calls

    before = len([call for call in calls if call[0] == "set_control_setpoint"])
    await hass.services.async_call(
        DOMAIN,
        "release",
        {"entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.async_block_till_done()
    after = len([call for call in calls if call[0] == "set_control_setpoint"])
    assert after == before + 1, calls
    assert calls[-1][1]["temperature"] == 0.0


async def test_manual_mode_uses_manual_flow(
    hass: HomeAssistant, enable_custom_integrations
):
    calls = await _register_services(hass)
    await _prepare_states(hass)

    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="otgw")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        DOMAIN,
        "set_manual_flow",
        {"flow": 45.0, "entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "set_runtime_mode",
        {"mode": "manual", "entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    setpoints = [
        data["temperature"]
        for service, data in calls
        if service == "set_control_setpoint"
    ]
    assert setpoints, calls
    assert setpoints[-1] == pytest.approx(45.0, abs=0.1), calls
