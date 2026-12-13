"""Pure thermostat controller: heating curve + PID correction.

The control law is a 1:1 port of the existing AppDaemon app:

    base   = 45.0 - 2.4 * (T_outdoor - 13.0)
    error  = Σ wᵢ (target + offsetᵢ - Tᵢ) / Σ wᵢ
    I     += error * dt_min            (only while the gate is open)
    D      = -(T_weighted - T_prev) / dt_min
    CS     = base + Kp*error + Ki*I + Kd*D
    CS    -= window_penalty            (if a window is open)
    CS     = 0                         (if the gate is closed)
    CS     = clamp(CS, flow_min, flow_max) if CS > 0 else 0

No Home Assistant imports: this module is unit-tested in isolation.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .const import (
    CONTROL_MODE_CURVE,
    CONTROL_MODE_CURVE_PID,
    CONTROL_MODE_PID,
    CONTROL_MODES,
    DEFAULT_COMFORT_BAND,
    DEFAULT_CORRECTION_MAX,
    DEFAULT_CORRECTION_MIN,
    DEFAULT_CURVE_OFFSET,
    DEFAULT_CURVE_REFERENCE_OUTDOOR,
    DEFAULT_CURVE_REFERENCE_ROOM,
    DEFAULT_CURVE_SLOPE,
    DEFAULT_DERIVATIVE_FILTER,
    DEFAULT_FLOW_MAX,
    DEFAULT_FLOW_MIN,
    DEFAULT_INTEGRAL_MAX,
    DEFAULT_INTEGRAL_MIN,
    DEFAULT_KD,
    DEFAULT_KI,
    DEFAULT_KP,
    DEFAULT_PID_BASE_FLOW,
    DEFAULT_RAMP_MAX_RATE,
    DEFAULT_RAMP_TAU,
    DEFAULT_SAMPLE_TIME_MINUTES,
    DEFAULT_WINDOW_PENALTY,
    GATE_MODE_SUPERVISORY,
    GATE_MODES,
    MODE_ACTIVE,
    MODE_MANUAL,
    MODE_OFF,
    MODE_SHADOW,
    MODES,
)
from .curve import HeatingCurve
from .pid import PIDController, PIDGains, PIDTerms, clamp


@dataclass(frozen=True, slots=True)
class RoomInput:
    """One room's contribution.

    ``target_offset`` is added to the room target, not to the measured
    temperature: the AppDaemon app computes ``target + offset - temperature``.
    ``pmv`` is kept for diagnostics only and never influences the control law.
    """

    temperature: float | None
    weight: float = 1.0
    target_offset: float = 0.0
    pmv: float | None = None


@dataclass(frozen=True, slots=True)
class ControllerConfig:
    """Configuration of the thermostat controller."""

    curve: HeatingCurve = field(
        default_factory=lambda: HeatingCurve(
            slope=DEFAULT_CURVE_SLOPE,
            offset=DEFAULT_CURVE_OFFSET,
            reference_outdoor=DEFAULT_CURVE_REFERENCE_OUTDOOR,
            reference_room=DEFAULT_CURVE_REFERENCE_ROOM,
            flow_min=DEFAULT_FLOW_MIN,
            flow_max=DEFAULT_FLOW_MAX,
        )
    )
    gains: PIDGains = field(
        default_factory=lambda: PIDGains(DEFAULT_KP, DEFAULT_KI, DEFAULT_KD)
    )
    flow_min: float = DEFAULT_FLOW_MIN
    flow_max: float = DEFAULT_FLOW_MAX
    comfort_band: float = DEFAULT_COMFORT_BAND
    gate_mode: str = GATE_MODE_SUPERVISORY
    control_mode: str = CONTROL_MODE_CURVE_PID
    pid_base_flow: float = DEFAULT_PID_BASE_FLOW
    ramp_tau: float = DEFAULT_RAMP_TAU
    ramp_max_rate: float = DEFAULT_RAMP_MAX_RATE
    window_penalty: float = DEFAULT_WINDOW_PENALTY
    release_when_idle: bool = True
    sample_time_minutes: float = DEFAULT_SAMPLE_TIME_MINUTES
    integral_min: float = DEFAULT_INTEGRAL_MIN
    integral_max: float = DEFAULT_INTEGRAL_MAX
    correction_min: float = DEFAULT_CORRECTION_MIN
    correction_max: float = DEFAULT_CORRECTION_MAX
    derivative_filter: float = DEFAULT_DERIVATIVE_FILTER

    def __post_init__(self) -> None:
        if self.control_mode not in CONTROL_MODES:
            raise ValueError(f"unknown control_mode: {self.control_mode}")
        if self.gate_mode not in GATE_MODES:
            raise ValueError(f"unknown gate_mode: {self.gate_mode}")
        if self.flow_min >= self.flow_max:
            raise ValueError("flow_min must be lower than flow_max")
        if self.ramp_tau <= 0:
            raise ValueError("ramp_tau must be > 0")
        if self.ramp_max_rate < 0:
            raise ValueError("ramp_max_rate must be >= 0")
        if self.sample_time_minutes <= 0:
            raise ValueError("sample_time_minutes must be > 0")


@dataclass(frozen=True, slots=True)
class ControlResult:
    """Output of one controller cycle."""

    flow_setpoint: float
    raw_flow: float
    curve_setpoint: float
    pid_correction: float
    error: float | None
    room_temperature: float | None
    weighted_offset: float | None
    demand: bool
    mode: str
    terms: PIDTerms | None


class ThermostatController:
    """Curve + PID cascade with ramp limiting and safety release."""

    def __init__(self, config: ControllerConfig) -> None:
        self.config = config
        self._gains = config.gains
        self._pid = PIDController(
            PIDGains(config.gains.kp, config.gains.ki, 0.0),
            config.correction_min,
            config.correction_max,
            integral_min=config.integral_min,
            integral_max=config.integral_max,
            derivative_filter=config.derivative_filter,
        )
        self._last_sent: float | None = None
        self._last_temperature: float | None = None
        self._last_update: float | None = None

    def reset(self, integral: float = 0.0) -> None:
        """Reset all controller state."""
        self._pid.reset(integral)
        self._last_sent = None
        self._last_temperature = None
        self._last_update = None

    def set_gains(self, gains: PIDGains) -> None:
        """Update the PID gains without losing the integral (bumpless)."""
        self._gains = gains
        self._pid.set_gains(PIDGains(gains.kp, gains.ki, 0.0))

    def seed_flow(self, flow: float) -> None:
        """Initialise the ramp from the flow the gateway is actually using."""
        if flow > 0 and (self._last_sent is None or self._last_sent <= 0):
            self._last_sent = flow

    def note_released(self) -> None:
        """Record that the gateway was released (CS=0)."""
        self._last_sent = 0.0

    def update(
        self,
        *,
        rooms: Iterable[RoomInput],
        target_temperature: float,
        outdoor_temperature: float | None,
        now: float,
        gate: bool = False,
        runtime_mode: str = MODE_ACTIVE,
        manual_flow: float | None = None,
        window_open: bool = False,
        dhw_active: bool = False,
        boiler_fault: bool = False,
        actual_flow: float | None = None,
    ) -> ControlResult:
        """Run one control cycle.

        ``gate`` is the Netatmo boiler request used by the *supervisory* mode.
        In *full* mode the controller decides the demand from the room error and
        ``gate`` is ignored. ``runtime_mode`` is one of ``off``, ``shadow``,
        ``active``, ``manual``; ``shadow`` computes the same value but the Home
        Assistant layer must not write it to the gateway.
        """
        if runtime_mode not in MODES:
            raise ValueError(f"unknown runtime_mode: {runtime_mode}")

        room_temperature = weighted_temperature(rooms)
        weighted_offset = weighted_target_offset(rooms)
        curve_setpoint = (
            None
            if outdoor_temperature is None
            else self.config.curve.raw_flow(outdoor_temperature, target_temperature)
        )

        if runtime_mode == MODE_OFF:
            return self._finish(
                flow=0.0,
                raw_flow=0.0,
                curve_setpoint=curve_setpoint or 0.0,
                correction=0.0,
                error=None
                if room_temperature is None
                else target_temperature + weighted_offset - room_temperature,
                room_temperature=room_temperature,
                weighted_offset=weighted_offset,
                demand=False,
                mode=MODE_OFF,
                terms=None,
                now=now,
            )

        if room_temperature is None or outdoor_temperature is None:
            return self._finish(
                flow=0.0,
                raw_flow=0.0,
                curve_setpoint=curve_setpoint or 0.0,
                correction=0.0,
                error=None,
                room_temperature=room_temperature,
                weighted_offset=weighted_offset,
                demand=False,
                mode="unavailable",
                terms=None,
                now=now,
            )

        error = target_temperature + weighted_offset - room_temperature
        dt_minutes = self._delta_time(now)
        supervised = self.config.gate_mode == GATE_MODE_SUPERVISORY

        # Derivative on the measurement, exactly as the AppDaemon app does.
        derivative = (
            0.0
            if self._last_temperature is None
            else -(room_temperature - self._last_temperature) / dt_minutes
        )
        d_term = self._gains.kd * derivative

        if dhw_active or boiler_fault:
            # Keep the derivative state in sync with the app, but do not
            # integrate while the boiler is unavailable for CH.
            self._pid.update(error, dt_minutes, integrate=False)
            self._last_temperature = room_temperature
            return self._finish(
                flow=0.0,
                raw_flow=0.0,
                curve_setpoint=curve_setpoint,
                correction=0.0,
                error=error,
                room_temperature=room_temperature,
                weighted_offset=weighted_offset,
                demand=False,
                mode="dhw" if dhw_active else "fault",
                terms=None,
                now=now,
            )

        if runtime_mode == MODE_MANUAL:
            demand = gate if supervised else True
        elif supervised:
            demand = bool(gate)
        else:
            demand = error > -self.config.comfort_band

        integrate = (gate if supervised else True) and runtime_mode != MODE_OFF
        raw_terms = self._pid.update(error, dt_minutes, integrate=integrate)
        correction = raw_terms.p + raw_terms.i + d_term
        terms = PIDTerms(
            p=raw_terms.p,
            i=raw_terms.i,
            d=d_term,
            output=correction,
            integral=raw_terms.integral,
            error=error,
        )

        if runtime_mode == MODE_MANUAL and demand:
            desired = (
                self.config.pid_base_flow if manual_flow is None else manual_flow
            )
        elif runtime_mode == MODE_MANUAL:
            desired = 0.0
        elif self.config.control_mode == CONTROL_MODE_CURVE:
            desired = curve_setpoint
        elif self.config.control_mode == CONTROL_MODE_PID:
            desired = self.config.pid_base_flow + correction
        else:  # CONTROL_MODE_CURVE_PID
            desired = curve_setpoint + correction

        if window_open:
            desired -= self.config.window_penalty

        if demand:
            desired = clamp(desired, self.config.flow_min, self.config.flow_max)
        else:
            desired = 0.0 if self.config.release_when_idle else self.config.flow_min

        raw_flow = desired
        flow = desired
        ramp_enabled = runtime_mode in (MODE_ACTIVE, MODE_MANUAL) and demand
        if ramp_enabled:
            if actual_flow is not None:
                self.seed_flow(actual_flow)
            flow = self._ramp(desired, dt_minutes)
            self._last_sent = flow
        else:
            self._last_sent = 0.0 if not demand or runtime_mode == MODE_SHADOW else None

        self._last_temperature = room_temperature

        return self._finish(
            flow=flow,
            raw_flow=raw_flow,
            curve_setpoint=curve_setpoint,
            correction=correction,
            error=error,
            room_temperature=room_temperature,
            weighted_offset=weighted_offset,
            demand=demand,
            mode=runtime_mode,
            terms=terms,
            now=now,
        )

    def export_state(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot of the controller state."""
        return {
            "pid": self._pid.export_state(),
            "last_sent": self._last_sent,
            "last_temperature": self._last_temperature,
            "last_update": self._last_update,
        }

    def import_state(self, state: dict[str, Any]) -> None:
        """Restore a snapshot produced by :meth:`export_state`."""
        pid_state = state.get("pid")
        if isinstance(pid_state, dict):
            self._pid.import_state(pid_state)
        last_sent = state.get("last_sent")
        last_temperature = state.get("last_temperature")
        last_update = state.get("last_update")
        self._last_sent = None if last_sent is None else float(last_sent)
        self._last_temperature = (
            None if last_temperature is None else float(last_temperature)
        )
        self._last_update = None if last_update is None else float(last_update)

    # ------------------------------------------------------------------ helpers

    def _delta_time(self, now: float) -> float:
        if self._last_update is None:
            dt = self.config.sample_time_minutes
        else:
            dt = (now - self._last_update) / 60.0
            if dt <= 0:
                dt = self.config.sample_time_minutes
        return clamp(dt, 0.1, 60.0)

    def _ramp(self, desired: float, dt_minutes: float) -> float:
        if self._last_sent is None or self._last_sent <= 0:
            return desired
        alpha = 1.0 - math.exp(-dt_minutes / max(self.config.ramp_tau, 0.1))
        ramped = self._last_sent + (desired - self._last_sent) * alpha
        max_delta = max(0.0, self.config.ramp_max_rate) * dt_minutes
        ramped = clamp(
            ramped,
            self._last_sent - max_delta,
            self._last_sent + max_delta,
        )
        return (
            clamp(ramped, self.config.flow_min, self.config.flow_max)
            if ramped > 0
            else 0.0
        )

    def _finish(
        self,
        *,
        flow: float,
        raw_flow: float,
        curve_setpoint: float,
        correction: float,
        error: float | None,
        room_temperature: float | None,
        weighted_offset: float | None,
        demand: bool,
        mode: str,
        terms: PIDTerms | None,
        now: float,
    ) -> ControlResult:
        self._last_update = now
        return ControlResult(
            flow_setpoint=flow,
            raw_flow=raw_flow,
            curve_setpoint=curve_setpoint,
            pid_correction=correction,
            error=error,
            room_temperature=room_temperature,
            weighted_offset=weighted_offset,
            demand=demand,
            mode=mode,
            terms=terms,
        )


def weighted_temperature(rooms: Iterable[RoomInput]) -> float | None:
    """Return the weighted average room temperature, or ``None`` without data."""
    total = 0.0
    total_weight = 0.0
    for room in rooms:
        if room.temperature is None or room.weight <= 0:
            continue
        total += room.temperature * room.weight
        total_weight += room.weight
    return total / total_weight if total_weight > 0 else None


def weighted_target_offset(rooms: Iterable[RoomInput]) -> float:
    """Return the weighted average target offset over rooms with valid data."""
    total = 0.0
    total_weight = 0.0
    for room in rooms:
        if room.temperature is None or room.weight <= 0:
            continue
        total += room.target_offset * room.weight
        total_weight += room.weight
    return total / total_weight if total_weight > 0 else 0.0


def weighted_pmv(rooms: Iterable[RoomInput]) -> float | None:
    """Return the weighted average PMV (diagnostic only)."""
    total = 0.0
    total_weight = 0.0
    for room in rooms:
        if room.pmv is None or room.weight <= 0:
            continue
        total += room.pmv * room.weight
        total_weight += room.weight
    return total / total_weight if total_weight > 0 else None
