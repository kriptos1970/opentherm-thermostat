from __future__ import annotations

from dataclasses import replace

import pytest
from opentherm_thermostat.const import (
    CONTROL_MODE_CURVE,
    CONTROL_MODE_CURVE_PID,
    GATE_MODE_FULL,
    GATE_MODE_SUPERVISORY,
    MODE_MANUAL,
    MODE_OFF,
    MODE_SHADOW,
)
from opentherm_thermostat.controller import (
    ControllerConfig,
    RoomInput,
    ThermostatController,
    weighted_pmv,
    weighted_target_offset,
    weighted_temperature,
)
from opentherm_thermostat.pid import PIDGains


def make_config(**overrides) -> ControllerConfig:
    return replace(ControllerConfig(), **overrides)


def make_controller(**overrides) -> ThermostatController:
    return ThermostatController(make_config(**overrides))


def test_weighted_temperature_and_offset() -> None:
    rooms = [
        RoomInput(temperature=20.0, weight=1.0, target_offset=1.0),
        RoomInput(temperature=22.0, weight=3.0, target_offset=-1.0),
        RoomInput(temperature=None, weight=5.0, target_offset=3.0),
    ]
    assert weighted_temperature(rooms) == pytest.approx(21.5)
    assert weighted_target_offset(rooms) == pytest.approx(-0.5)
    assert weighted_temperature([RoomInput(None)]) is None


def test_weighted_pmv_is_diagnostic_only() -> None:
    rooms = [
        RoomInput(temperature=20.0, weight=1.0, pmv=-0.5),
        RoomInput(temperature=22.0, weight=1.0, pmv=0.5),
    ]
    assert weighted_pmv(rooms) == pytest.approx(0.0)


def test_error_uses_target_offset() -> None:
    controller = make_controller(control_mode=CONTROL_MODE_CURVE)
    result = controller.update(
        rooms=[RoomInput(temperature=20.0, weight=1.0, target_offset=1.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
    )
    assert result.room_temperature == pytest.approx(20.0)
    assert result.weighted_offset == pytest.approx(1.0)
    assert result.error == pytest.approx(2.0)
    assert result.demand is True
    assert result.flow_setpoint == pytest.approx(45.0)


def test_curve_pid_first_tick() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE_PID,
        gains=PIDGains(kp=2.0, ki=0.05, kd=0.0),
    )
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=10.0,
        now=0.0,
        gate=True,
    )
    # curve 52.2 + (2*1 + 0.05*0.5) = 54.225
    assert result.curve_setpoint == pytest.approx(52.2)
    assert result.pid_correction == pytest.approx(2.025)
    assert result.raw_flow == pytest.approx(54.225)
    assert result.flow_setpoint == pytest.approx(54.225)


def test_gate_closed_releases_and_does_not_integrate() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE_PID,
        gains=PIDGains(kp=2.0, ki=0.05, kd=0.0),
    )
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=10.0,
        now=0.0,
        gate=False,
    )
    assert result.demand is False
    assert result.flow_setpoint == 0.0
    assert controller.export_state()["pid"]["integral"] == pytest.approx(0.0)

    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=10.0,
        now=30.0,
        gate=True,
    )
    assert result.demand is True
    assert controller.export_state()["pid"]["integral"] == pytest.approx(0.5)


def test_window_penalty_is_subtracted() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE,
        flow_min=0.0,
        flow_max=60.0,
        window_penalty=10.0,
    )
    result = controller.update(
        rooms=[RoomInput(temperature=21.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        window_open=True,
    )
    assert result.demand is True
    assert result.flow_setpoint == pytest.approx(35.0)


def test_manual_mode_uses_manual_flow() -> None:
    controller = make_controller(gate_mode=GATE_MODE_SUPERVISORY)
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        runtime_mode=MODE_MANUAL,
        manual_flow=45.0,
    )
    assert result.demand is True
    assert result.flow_setpoint == pytest.approx(45.0)


def test_manual_mode_requires_gate_in_supervisory() -> None:
    controller = make_controller(gate_mode=GATE_MODE_SUPERVISORY)
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=False,
        runtime_mode=MODE_MANUAL,
        manual_flow=45.0,
    )
    assert result.demand is False
    assert result.flow_setpoint == 0.0


def test_ramp_starts_from_actual_flow() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE,
        flow_min=0.0,
        flow_max=60.0,
        ramp_tau=20.0,
        ramp_max_rate=1.0,
    )
    result = controller.update(
        rooms=[RoomInput(temperature=21.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        actual_flow=40.0,
    )
    # alpha = 1 - exp(-0.5/20) = 0.0246909; 40 + 5*alpha = 40.12345
    assert result.flow_setpoint == pytest.approx(40.123454, abs=1e-5)


def test_shadow_computes_without_ramp() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE,
        flow_min=0.0,
        flow_max=60.0,
    )
    result = controller.update(
        rooms=[RoomInput(temperature=21.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        runtime_mode=MODE_SHADOW,
        actual_flow=40.0,
    )
    assert result.mode == MODE_SHADOW
    assert result.flow_setpoint == pytest.approx(45.0)
    assert controller.export_state()["last_sent"] == 0.0


def test_full_mode_uses_room_error_instead_of_gate() -> None:
    controller = make_controller(
        gate_mode=GATE_MODE_FULL,
        control_mode=CONTROL_MODE_CURVE_PID,
        gains=PIDGains(kp=2.0, ki=0.05, kd=0.0),
    )
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=False,
    )
    assert result.demand is True
    assert result.flow_setpoint == pytest.approx(47.025)


def test_full_mode_releases_above_comfort_band() -> None:
    controller = make_controller(gate_mode=GATE_MODE_FULL, comfort_band=0.5)
    result = controller.update(
        rooms=[RoomInput(temperature=22.5)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=False,
    )
    assert result.demand is False
    assert result.flow_setpoint == 0.0


def test_dhw_and_fault_release() -> None:
    controller = make_controller()
    dhw = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        dhw_active=True,
    )
    assert dhw.mode == "dhw"
    assert dhw.flow_setpoint == 0.0

    fault = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=30.0,
        gate=True,
        boiler_fault=True,
    )
    assert fault.mode == "fault"
    assert fault.flow_setpoint == 0.0


def test_unavailable_releases() -> None:
    controller = make_controller()
    result = controller.update(
        rooms=[RoomInput(temperature=None)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
    )
    assert result.mode == "unavailable"
    assert result.flow_setpoint == 0.0


def test_off_mode_releases() -> None:
    controller = make_controller()
    result = controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
        runtime_mode=MODE_OFF,
    )
    assert result.mode == MODE_OFF
    assert result.flow_setpoint == 0.0


def test_integral_is_clamped() -> None:
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE_PID,
        gains=PIDGains(kp=0.0, ki=0.05, kd=0.0),
        flow_min=0.0,
        flow_max=60.0,
    )
    for step in range(100):
        controller.update(
            rooms=[RoomInput(temperature=10.0)],
            target_temperature=20.0,
            outdoor_temperature=13.0,
            now=step * 30.0,
            gate=True,
        )
    assert controller.export_state()["pid"]["integral"] == pytest.approx(20.0)


def test_export_import_state() -> None:
    controller = make_controller()
    controller.update(
        rooms=[RoomInput(temperature=20.0)],
        target_temperature=21.0,
        outdoor_temperature=13.0,
        now=0.0,
        gate=True,
    )
    state = controller.export_state()

    restored = make_controller()
    restored.import_state(state)
    assert restored.export_state()["pid"]["integral"] == pytest.approx(
        state["pid"]["integral"]
    )
    assert restored.export_state()["last_sent"] == state["last_sent"]


def test_parity_with_appdaemon_control_law() -> None:
    """The raw flow must match the AppDaemon formula tick by tick."""

    steps = [
        (10.0, 20.0, 21.0, 0.0, True, False),
        (10.0, 20.2, 21.0, 0.0, True, False),
        (12.0, 20.4, 21.0, 0.5, True, False),
        (8.0, 20.6, 21.0, 0.0, True, True),
        (8.0, 20.8, 21.0, 0.0, False, False),
        (8.0, 20.9, 21.0, 0.0, True, False),
        (15.0, 21.2, 21.0, 0.0, True, False),
        (20.0, 21.5, 21.0, 0.0, True, False),
        (20.0, 21.8, 21.0, 0.0, False, False),
    ]

    def reference() -> list[float]:
        integral = 0.0
        last_temp: float | None = None
        output: list[float] = []
        for t_out, t_room, target, offset, gate, window in steps:
            error = target + offset - t_room
            base = 45.0 - 2.4 * (t_out - 13.0)
            if gate:
                integral = max(-20.0, min(20.0, integral + error * 0.5))
            derivative = (
                0.0 if last_temp is None else -(t_room - last_temp) / 0.5
            )
            cs = base + 2.0 * error + 0.05 * integral + 0.0 * derivative
            if window:
                cs -= 10.0
            if not gate:
                cs = 0.0
            cs = max(40.0, min(55.0, cs)) if cs > 0 else 0.0
            output.append(cs)
            last_temp = t_room
        return output

    expected = reference()
    controller = make_controller(
        control_mode=CONTROL_MODE_CURVE_PID,
        gains=PIDGains(kp=2.0, ki=0.05, kd=0.0),
        flow_min=40.0,
        flow_max=55.0,
        window_penalty=10.0,
        sample_time_minutes=0.5,
    )

    for index, (t_out, t_room, target, offset, gate, window) in enumerate(steps):
        result = controller.update(
            rooms=[RoomInput(temperature=t_room, target_offset=offset)],
            target_temperature=target,
            outdoor_temperature=t_out,
            now=index * 30.0,
            gate=gate,
            window_open=window,
        )
        assert result.raw_flow == pytest.approx(expected[index], abs=1e-6)
