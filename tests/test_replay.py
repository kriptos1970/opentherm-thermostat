from __future__ import annotations

import pytest
from opentherm_thermostat.const import CONTROL_MODE_CURVE_PID, MODE_ACTIVE
from opentherm_thermostat.controller import ControllerConfig
from opentherm_thermostat.pid import PIDGains
from opentherm_thermostat.replay import ReplaySample, replay


def test_replay_matches_the_reference_law() -> None:
    steps = [
        (10.0, 20.0, 21.0, True, False),
        (10.0, 20.2, 21.0, True, False),
        (12.0, 20.4, 21.0, True, False),
        (8.0, 20.6, 21.0, True, True),
        (8.0, 20.8, 21.0, False, False),
        (8.0, 20.9, 21.0, True, False),
    ]

    integral = 0.0
    last_temp: float | None = None
    samples: list[ReplaySample] = []
    for index, (outdoor, room, target, gate, window) in enumerate(steps):
        error = target - room
        base = 45.0 - 2.4 * (outdoor - 13.0)
        if gate:
            integral = max(-20.0, min(20.0, integral + error * 0.5))
        derivative = 0.0 if last_temp is None else -(room - last_temp) / 0.5
        reference = base + 2.0 * error + 0.05 * integral + 0.0 * derivative
        if window:
            reference -= 10.0
        if not gate:
            reference = 0.0
        reference = max(40.0, min(55.0, reference)) if reference > 0 else 0.0
        samples.append(
            ReplaySample(
                timestamp=index * 30.0,
                room=room,
                outdoor=outdoor,
                target=target,
                gate=gate,
                reference=reference,
                window=window,
                mode=MODE_ACTIVE,
            )
        )
        last_temp = room

    config = ControllerConfig(
        gains=PIDGains(kp=2.0, ki=0.05, kd=0.0),
        flow_min=40.0,
        flow_max=55.0,
        window_penalty=10.0,
        control_mode=CONTROL_MODE_CURVE_PID,
    )
    result = replay(samples, config)

    assert result.count == len(samples)
    assert result.mae == pytest.approx(0.0, abs=1e-6)
    assert result.max_error == pytest.approx(0.0, abs=1e-6)


def test_replay_empty() -> None:
    result = replay([], ControllerConfig())
    assert result.count == 0
    assert result.pairs == ()
