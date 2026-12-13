"""PID autotuning and heating-curve fitting.

Pure Python: no numpy/scipy, no Home Assistant imports. Unit-tested in isolation.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any

from .const import (
    DEFAULT_AUTOTUNE_MAX_DELAY_STEPS,
    DEFAULT_AUTOTUNE_MAX_RELATIVE_CHANGE,
    DEFAULT_AUTOTUNE_MIN_SAMPLES,
)
from .pid import PIDGains, clamp


@dataclass(frozen=True, slots=True)
class Sample:
    """One observation used for identification."""

    timestamp: float
    room: float
    flow: float
    outdoor: float


@dataclass(frozen=True, slots=True)
class FOPDTModel:
    """First-order-plus-dead-time model of the room response."""

    gain: float
    time_constant: float
    dead_time: float
    bias: float
    rmse: float
    r2: float
    samples: int
    delay_steps: int


@dataclass(frozen=True, slots=True)
class TuningSuggestion:
    """Proposed PID gains and the model they come from."""

    kp: float
    ki: float
    kd: float
    model: FOPDTModel
    confidence: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CurveSuggestion:
    """Proposed heating-curve parameters."""

    slope: float
    offset: float
    r2: float
    samples: int
    warnings: tuple[str, ...] = ()


def identify_fopdt(
    samples: list[Sample],
    sample_time: float,
    *,
    max_delay_steps: int = DEFAULT_AUTOTUNE_MAX_DELAY_STEPS,
    min_samples: int = DEFAULT_AUTOTUNE_MIN_SAMPLES,
) -> FOPDTModel:
    """Identify a FOPDT model from observations.

    Fits ``room[k+1] = a*room[k] + b*flow[k-d] + c*outdoor[k] + e`` and returns
    the equivalent gain, time constant and dead time.
    """
    if sample_time <= 0:
        raise ValueError("sample_time must be > 0")
    if len(samples) < min_samples:
        raise ValueError(
            f"not enough samples: {len(samples)} < {min_samples}"
        )
    if len(samples) < max_delay_steps + 10:
        raise ValueError("not enough samples for the requested delay range")

    ordered = sorted(samples, key=lambda s: s.timestamp)
    flows = [s.flow for s in ordered]
    if statistics.pstdev(flows) < 0.1:
        raise ValueError("flow setpoint has no excitation; cannot identify the model")

    best: tuple[float, list[float], int] | None = None
    predictions: list[float] = []
    targets: list[float] = []

    for delay in range(max_delay_steps + 1):
        rows: list[list[float]] = []
        row_targets: list[float] = []
        for index in range(delay, len(ordered) - 1):
            rows.append(
                [
                    ordered[index].room,
                    ordered[index - delay].flow,
                    ordered[index].outdoor,
                    1.0,
                ]
            )
            row_targets.append(ordered[index + 1].room)

        coefficients = _least_squares(rows, row_targets)
        if coefficients is None:
            continue

        row_predictions = [_dot(row, coefficients) for row in rows]
        rmse = _rmse(row_targets, row_predictions)
        if best is None or rmse < best[0]:
            best = (rmse, coefficients, delay)
            predictions = row_predictions
            targets = row_targets

    if best is None:
        raise ValueError("could not fit the model")

    rmse, coefficients, delay = best
    a, b, _c, bias = coefficients

    if not (0.0 < a < 1.0):
        raise ValueError(f"invalid discrete pole a={a}; the room does not settle")
    if b == 0.0:
        raise ValueError("flow has no measurable effect on the room")

    gain = b / (1.0 - a)
    time_constant = -sample_time / math.log(a)
    dead_time = delay * sample_time
    r2 = _r_squared(targets, predictions)

    return FOPDTModel(
        gain=gain,
        time_constant=time_constant,
        dead_time=dead_time,
        bias=bias,
        rmse=rmse,
        r2=r2,
        samples=len(targets),
        delay_steps=delay,
    )


def imc_tuning(model: FOPDTModel, *, lambda_factor: float = 3.0) -> PIDGains:
    """Return PI gains using IMC/lambda tuning."""
    if model.gain <= 0:
        raise ValueError("model gain must be positive for IMC tuning")
    if model.time_constant <= 0:
        raise ValueError("model time constant must be positive")
    if lambda_factor <= 0:
        raise ValueError("lambda_factor must be > 0")

    lam = max(model.time_constant / lambda_factor, model.dead_time, 1.0)
    kp = model.time_constant / (model.gain * (lam + model.dead_time))
    ti = model.time_constant
    ki = kp / ti
    return PIDGains(kp=kp, ki=ki, kd=0.0)


def suggest_tuning(
    samples: list[Sample],
    sample_time: float,
    current: PIDGains,
    *,
    max_relative_change: float = DEFAULT_AUTOTUNE_MAX_RELATIVE_CHANGE,
    max_delay_steps: int = DEFAULT_AUTOTUNE_MAX_DELAY_STEPS,
    min_samples: int = DEFAULT_AUTOTUNE_MIN_SAMPLES,
) -> TuningSuggestion:
    """Identify the model, propose gains and bound the change.

    The proposal is never applied automatically: callers must show it to the user.
    """
    model = identify_fopdt(
        samples,
        sample_time,
        max_delay_steps=max_delay_steps,
        min_samples=min_samples,
    )
    proposed = imc_tuning(model)

    kp = _bounded_change(proposed.kp, current.kp, max_relative_change)
    ki = _bounded_change(proposed.ki, current.ki, max_relative_change, floor=0.0)
    kd = _bounded_change(proposed.kd, current.kd, max_relative_change, floor=0.0)

    warnings = _model_warnings(model, samples)

    confidence = (
        0.55 * clamp(model.r2, 0.0, 1.0)
        + 0.25 * clamp(model.samples / 300.0, 0.0, 1.0)
        + 0.20 * clamp(statistics.pstdev([s.flow for s in samples]) / 3.0, 0.0, 1.0)
    )
    if warnings:
        confidence *= 0.8
    confidence = clamp(confidence, 0.0, 1.0)

    return TuningSuggestion(
        kp=kp,
        ki=ki,
        kd=kd,
        model=model,
        confidence=confidence,
        warnings=warnings,
    )


def fit_curve(
    samples: list[Sample],
    *,
    reference_outdoor: float = 13.0,
    min_samples: int = 20,
) -> CurveSuggestion:
    """Fit the linear heating curve ``flow = offset + slope*(ref - outdoor)``."""
    usable = [s for s in samples if s.flow > 0]
    if len(usable) < min_samples:
        raise ValueError(f"not enough samples: {len(usable)} < {min_samples}")

    outdoors = [s.outdoor for s in usable]
    if max(outdoors) - min(outdoors) < 2.0:
        raise ValueError("outdoor temperature range is too narrow to fit a curve")

    rows = [[1.0, s.outdoor] for s in usable]
    targets = [s.flow for s in usable]
    coefficients = _least_squares(rows, targets)
    if coefficients is None:
        raise ValueError("could not fit the curve")

    intercept, outdoor_coefficient = coefficients
    slope = -outdoor_coefficient
    offset = intercept - slope * reference_outdoor

    predictions = [_dot(row, coefficients) for row in rows]
    r2 = _r_squared(targets, predictions)

    warnings: list[str] = []
    if slope <= 0:
        warnings.append("fitted slope is not positive; the data may not reflect heating")
    if r2 < 0.5:
        warnings.append("low fit quality (r2 < 0.5)")

    return CurveSuggestion(
        slope=slope,
        offset=offset,
        r2=r2,
        samples=len(usable),
        warnings=tuple(warnings),
    )


# --------------------------------------------------------------------- internals


def _model_warnings(model: FOPDTModel, samples: list[Sample]) -> tuple[str, ...]:
    warnings: list[str] = []
    if model.gain <= 0:
        warnings.append("model gain is not positive; check flow/room mapping")
    if model.r2 < 0.5:
        warnings.append("low fit quality (r2 < 0.5)")
    if model.samples < 200:
        warnings.append("short dataset; prefer at least two weeks of history")
    if statistics.pstdev([s.flow for s in samples]) < 1.0:
        warnings.append("little flow excitation; the model may be unreliable")
    if model.dead_time == 0:
        warnings.append("zero dead time detected; the fit may be over-confident")
    return tuple(warnings)


def _bounded_change(
    new: float,
    old: float,
    max_relative_change: float,
    *,
    floor: float = 0.0,
) -> float:
    """Limit a proposed gain to a relative change from the current value."""
    if old <= 0:
        return max(floor, new)
    lower = max(floor, old * (1.0 - max_relative_change))
    upper = old * (1.0 + max_relative_change)
    return clamp(new, lower, upper)


def _least_squares(
    rows: list[list[float]],
    targets: list[float],
) -> list[float] | None:
    """Solve ordinary least squares via the normal equations."""
    if not rows or len(rows) != len(targets):
        return None
    size = len(rows[0])
    matrix = [[0.0] * size for _ in range(size)]
    vector = [0.0] * size

    for row, target in zip(rows, targets, strict=True):
        for i in range(size):
            vector[i] += row[i] * target
            for j in range(size):
                matrix[i][j] += row[i] * row[j]

    # Tiny ridge term: makes a singular system solvable and is negligible
    # compared to the scale of real data.
    for i in range(size):
        matrix[i][i] += 1e-9

    return _gaussian_elimination(matrix, vector)


def _gaussian_elimination(
    matrix: list[list[float]],
    vector: list[float],
) -> list[float] | None:
    size = len(vector)
    augmented = [row[:] + [vector[index]] for index, row in enumerate(matrix)]

    for column in range(size):
        pivot = max(range(column, size), key=lambda r: abs(augmented[r][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]

        pivot_value = augmented[column][column]
        for j in range(column, size + 1):
            augmented[column][j] /= pivot_value

        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for j in range(column, size + 1):
                augmented[row][j] -= factor * augmented[column][j]

    return [augmented[i][size] for i in range(size)]


def _dot(row: list[float], coefficients: list[float]) -> float:
    return sum(value * coefficient for value, coefficient in zip(row, coefficients, strict=True))


def _squared_errors(targets: list[float], predictions: list[float]) -> float:
    return sum(
        (target - prediction) ** 2
        for target, prediction in zip(targets, predictions, strict=True)
    )


def _rmse(targets: list[float], predictions: list[float]) -> float:
    return math.sqrt(_squared_errors(targets, predictions) / len(targets))


def _r_squared(targets: list[float], predictions: list[float]) -> float:
    mean = sum(targets) / len(targets)
    total = sum((target - mean) ** 2 for target in targets)
    if total <= 0:
        return 0.0
    residual = _squared_errors(targets, predictions)
    return clamp(1.0 - residual / total, 0.0, 1.0)


def model_to_dict(model: FOPDTModel) -> dict[str, Any]:
    """Serialise a model for diagnostics."""
    return {
        "gain": model.gain,
        "time_constant": model.time_constant,
        "dead_time": model.dead_time,
        "bias": model.bias,
        "rmse": model.rmse,
        "r2": model.r2,
        "samples": model.samples,
        "delay_steps": model.delay_steps,
    }
