"""Replay historical samples through the controller.

Used to compare the new control law with the AppDaemon log before any cutover.
Pure Python, no Home Assistant imports.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .const import MODE_ACTIVE, MODES
from .controller import ControllerConfig, RoomInput, ThermostatController


@dataclass(frozen=True, slots=True)
class ReplaySample:
    """One historical row, reduced to what the controller needs."""

    timestamp: float
    room: float
    outdoor: float
    target: float
    gate: bool
    reference: float
    window: bool = False
    mode: str = MODE_ACTIVE


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Comparison between the old and the new control setpoint."""

    count: int
    mae: float
    rmse: float
    max_error: float
    pairs: tuple[tuple[float, float], ...]


def replay(
    samples: list[ReplaySample],
    config: ControllerConfig,
    *,
    sample_time_minutes: float = 0.5,
) -> ReplayResult:
    """Run the controller over *samples* and compare with the reference CS."""
    controller = ThermostatController(config)
    errors: list[float] = []
    pairs: list[tuple[float, float]] = []

    for index, sample in enumerate(samples):
        mode = sample.mode if sample.mode in MODES else MODE_ACTIVE
        result = controller.update(
            rooms=[RoomInput(temperature=sample.room)],
            target_temperature=sample.target,
            outdoor_temperature=sample.outdoor,
            now=index * sample_time_minutes * 60.0,
            gate=sample.gate,
            runtime_mode=mode,
            window_open=sample.window,
        )
        errors.append(result.raw_flow - sample.reference)
        pairs.append((result.raw_flow, sample.reference))

    if not errors:
        return ReplayResult(0, 0.0, 0.0, 0.0, ())

    mae = sum(abs(error) for error in errors) / len(errors)
    rmse = math.sqrt(sum(error * error for error in errors) / len(errors))
    max_error = max(abs(error) for error in errors)
    return ReplayResult(
        count=len(errors),
        mae=mae,
        rmse=rmse,
        max_error=max_error,
        pairs=tuple(pairs),
    )
