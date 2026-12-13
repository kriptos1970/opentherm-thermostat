from __future__ import annotations

import math
import random

import pytest
from opentherm_thermostat.autotune import (
    Sample,
    fit_curve,
    identify_fopdt,
    imc_tuning,
    suggest_tuning,
)
from opentherm_thermostat.pid import PIDGains


def make_samples(
    count: int = 600,
    sample_time: float = 60.0,
    a: float = 0.9,
    b: float = 0.05,
    c: float = -0.02,
    bias: float = -0.05,
    delay: int = 2,
    noise: float = 0.001,
) -> list[Sample]:
    rng = random.Random(7)
    flow = [45.0 + 2.0 * math.sin(index / 20.0) for index in range(count)]
    outdoor = [10.0 + 2.0 * math.sin(index / 50.0) for index in range(count)]
    room = [20.0 for _ in range(count)]
    for index in range(delay, count - 1):
        room[index + 1] = (
            a * room[index]
            + b * flow[index - delay]
            + c * outdoor[index]
            + bias
            + rng.gauss(0.0, noise)
        )
    return [
        Sample(
            timestamp=index * sample_time,
            room=room[index],
            flow=flow[index],
            outdoor=outdoor[index],
        )
        for index in range(count)
    ]


def test_identify_fopdt_recovers_model() -> None:
    samples = make_samples()
    model = identify_fopdt(samples, 60.0)

    assert model.delay_steps == 2
    assert model.dead_time == pytest.approx(120.0)
    assert model.gain == pytest.approx(0.5, rel=0.1)
    assert model.time_constant == pytest.approx(569.6, rel=0.15)
    assert model.r2 > 0.9


def test_imc_tuning_returns_positive_pi() -> None:
    model = identify_fopdt(make_samples(), 60.0)
    gains = imc_tuning(model)
    assert gains.kp > 0
    assert gains.ki > 0
    assert gains.kd == 0.0


def test_suggest_tuning_is_bounded() -> None:
    current = PIDGains(kp=2.0, ki=0.05, kd=0.0)
    suggestion = suggest_tuning(make_samples(), 60.0, current)

    assert 1.4 - 1e-9 <= suggestion.kp <= 2.6 + 1e-9
    assert 0.035 - 1e-9 <= suggestion.ki <= 0.065 + 1e-9
    assert 0.0 <= suggestion.confidence <= 1.0
    assert suggestion.model.gain > 0


def test_fit_curve_recovers_parameters() -> None:
    rng = random.Random(3)
    samples = []
    for index in range(200):
        outdoor = index / 10.0
        flow = 45.0 - 2.4 * (outdoor - 13.0) + rng.gauss(0.0, 0.05)
        samples.append(
            Sample(timestamp=index * 60.0, room=20.0, flow=flow, outdoor=outdoor)
        )

    result = fit_curve(samples, reference_outdoor=13.0)
    assert result.slope == pytest.approx(2.4, rel=0.02)
    assert result.offset == pytest.approx(45.0, abs=0.2)
    assert result.r2 > 0.99


def test_fit_curve_rejects_narrow_outdoor_range() -> None:
    samples = [
        Sample(timestamp=index * 60.0, room=20.0, flow=45.0, outdoor=10.0)
        for index in range(50)
    ]
    with pytest.raises(ValueError):
        fit_curve(samples)


def test_identify_rejects_insufficient_samples() -> None:
    samples = make_samples(count=20)
    with pytest.raises(ValueError):
        identify_fopdt(samples, 60.0)


def test_identify_rejects_no_excitation() -> None:
    samples = [
        Sample(timestamp=index * 60.0, room=20.0, flow=45.0, outdoor=10.0)
        for index in range(100)
    ]
    with pytest.raises(ValueError):
        identify_fopdt(samples, 60.0)
