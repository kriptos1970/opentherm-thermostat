from __future__ import annotations

import pytest
from opentherm_thermostat.pid import PIDController, PIDGains


def make_pid(
    kp: float = 2.0,
    ki: float = 0.0,
    kd: float = 0.0,
    output_min: float = -10.0,
    output_max: float = 10.0,
    **kwargs,
) -> PIDController:
    return PIDController(
        PIDGains(kp=kp, ki=ki, kd=kd),
        output_min,
        output_max,
        **kwargs,
    )


def test_proportional_term() -> None:
    pid = make_pid(kp=2.0)
    terms = pid.update(1.0, 1.0)
    assert terms.p == pytest.approx(2.0)
    assert terms.i == 0.0
    assert terms.d == 0.0
    assert terms.output == pytest.approx(2.0)


def test_integral_accumulates() -> None:
    pid = make_pid(kp=0.0, ki=1.0, output_min=-100.0, output_max=100.0)
    first = pid.update(1.0, 1.0)
    second = pid.update(1.0, 1.0)
    assert first.integral == pytest.approx(1.0)
    assert second.integral == pytest.approx(2.0)
    assert second.output == pytest.approx(2.0)


def test_anti_windup_clamps_integral_to_output() -> None:
    pid = make_pid(kp=0.0, ki=1.0, output_min=-10.0, output_max=10.0)
    for _ in range(100):
        terms = pid.update(1.0, 1.0)
    assert terms.output == pytest.approx(10.0)
    assert terms.integral == pytest.approx(10.0)


def test_absolute_integral_limits() -> None:
    pid = make_pid(
        kp=0.0,
        ki=1.0,
        output_min=-100.0,
        output_max=100.0,
        integral_min=-5.0,
        integral_max=5.0,
    )
    for _ in range(100):
        terms = pid.update(1.0, 1.0)
    assert terms.integral == pytest.approx(5.0)
    assert terms.output == pytest.approx(5.0)


def test_derivative_on_error() -> None:
    pid = make_pid(kp=0.0, ki=0.0, kd=1.0, output_min=-100.0, output_max=100.0)
    first = pid.update(0.0, 1.0)
    second = pid.update(1.0, 1.0)
    assert first.d == 0.0
    assert second.d == pytest.approx(1.0)
    assert second.output == pytest.approx(1.0)


def test_derivative_filter_smooths() -> None:
    pid = make_pid(
        kp=0.0,
        ki=0.0,
        kd=1.0,
        output_min=-100.0,
        output_max=100.0,
        derivative_filter=1.0,
    )
    pid.update(0.0, 1.0)
    terms = pid.update(1.0, 1.0)
    # alpha = 1 / (1 + 1) = 0.5
    assert terms.d == pytest.approx(0.5)


def test_reset_clears_state() -> None:
    pid = make_pid(kp=0.0, ki=1.0, output_min=-100.0, output_max=100.0)
    pid.update(1.0, 1.0)
    pid.reset()
    terms = pid.update(0.0, 1.0)
    assert terms.integral == 0.0
    assert terms.output == 0.0


def test_export_import_state() -> None:
    pid = make_pid(kp=0.0, ki=1.0, output_min=-100.0, output_max=100.0)
    pid.update(1.0, 1.0)
    pid.update(1.0, 1.0)
    state = pid.export_state()

    restored = make_pid(kp=0.0, ki=1.0, output_min=-100.0, output_max=100.0)
    restored.import_state(state)
    terms = restored.update(0.0, 1.0)
    assert terms.integral == pytest.approx(2.0)


def test_gains_validation() -> None:
    with pytest.raises(ValueError):
        PIDGains(kp=-1.0, ki=0.0)
    with pytest.raises(ValueError):
        make_pid(output_min=10.0, output_max=10.0)
    with pytest.raises(ValueError):
        make_pid(output_min=10.0, output_max=5.0)


def test_invalid_dt() -> None:
    pid = make_pid()
    with pytest.raises(ValueError):
        pid.update(1.0, 0.0)
