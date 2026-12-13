"""Pure PID controller.

No Home Assistant imports: this module is unit-tested in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def clamp(value: float, lower: float, upper: float) -> float:
    """Clamp *value* to the inclusive range [lower, upper]."""
    return max(lower, min(upper, value))


@dataclass(frozen=True, slots=True)
class PIDGains:
    """PID gains."""

    kp: float
    ki: float
    kd: float = 0.0

    def __post_init__(self) -> None:
        for name, value in (("kp", self.kp), ("ki", self.ki), ("kd", self.kd)):
            if value < 0:
                raise ValueError(f"{name} must be >= 0, got {value}")


@dataclass(frozen=True, slots=True)
class PIDTerms:
    """Result of one PID update, split into its components."""

    p: float
    i: float
    d: float
    output: float
    integral: float
    error: float


class PIDController:
    """Positional PID with conditional-integration anti-windup.

    The controller is deliberately small and stateful: the integral is the only
    state that matters across cycles, and it can be exported/imported so the HA
    layer can persist it across restarts.
    """

    def __init__(
        self,
        gains: PIDGains,
        output_min: float,
        output_max: float,
        *,
        integral_min: float = float("-inf"),
        integral_max: float = float("inf"),
        derivative_filter: float = 0.0,
    ) -> None:
        if output_min >= output_max:
            raise ValueError("output_min must be lower than output_max")
        if integral_min > integral_max:
            raise ValueError("integral_min must be lower than integral_max")
        if derivative_filter < 0:
            raise ValueError("derivative_filter must be >= 0")

        self._gains = gains
        self._output_min = output_min
        self._output_max = output_max
        self._integral_min = integral_min
        self._integral_max = integral_max
        self._derivative_filter = derivative_filter

        self._integral = 0.0
        self._prev_error: float | None = None
        self._filtered_derivative = 0.0

    @property
    def gains(self) -> PIDGains:
        return self._gains

    @property
    def integral(self) -> float:
        return self._integral

    def set_gains(self, gains: PIDGains) -> None:
        """Replace the gains without resetting the integral (bumpless)."""
        self._gains = gains

    def reset(self, integral: float = 0.0) -> None:
        """Reset the internal state."""
        self._integral = clamp(integral, self._integral_min, self._integral_max)
        self._prev_error = None
        self._filtered_derivative = 0.0

    def update(self, error: float, dt: float, *, integrate: bool = True) -> PIDTerms:
        """Advance the controller by *dt* for the given *error*.

        With ``integrate=False`` the integral is held while the derivative and
        the previous error are still updated. This mirrors the AppDaemon app,
        which computes the derivative on every tick but only integrates while
        the boiler gate is open.
        """
        if dt <= 0:
            raise ValueError("dt must be > 0")

        gains = self._gains

        # Derivative on error, with optional first-order low-pass filter.
        raw_derivative = (
            0.0 if self._prev_error is None else (error - self._prev_error) / dt
        )
        if self._derivative_filter > 0:
            alpha = dt / (self._derivative_filter + dt)
            self._filtered_derivative += alpha * (raw_derivative - self._filtered_derivative)
        else:
            self._filtered_derivative = raw_derivative

        p_term = gains.kp * error
        d_term = gains.kd * self._filtered_derivative

        candidate_integral = (
            self._integral + error * dt if integrate else self._integral
        )
        candidate_integral = clamp(
            candidate_integral, self._integral_min, self._integral_max
        )

        if gains.ki > 0:
            # Back-calculation: keep the integral such that the output can stay
            # inside its limits for the current P and D terms.
            integral_lower = (self._output_min - p_term - d_term) / gains.ki
            integral_upper = (self._output_max - p_term - d_term) / gains.ki
            self._integral = clamp(
                candidate_integral, integral_lower, integral_upper
            )
        else:
            self._integral = 0.0

        i_term = gains.ki * self._integral
        output = clamp(p_term + i_term + d_term, self._output_min, self._output_max)

        self._prev_error = error

        return PIDTerms(
            p=p_term,
            i=i_term,
            d=d_term,
            output=output,
            integral=self._integral,
            error=error,
        )

    def export_state(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot of the controller state."""
        return {
            "integral": self._integral,
            "prev_error": self._prev_error,
            "filtered_derivative": self._filtered_derivative,
        }

    def import_state(self, state: dict[str, Any]) -> None:
        """Restore a snapshot produced by :meth:`export_state`."""
        integral = _as_float(state.get("integral"), 0.0)
        prev_error = state.get("prev_error")
        filtered_derivative = _as_float(state.get("filtered_derivative"), 0.0)

        self._integral = clamp(integral, self._integral_min, self._integral_max)
        self._prev_error = None if prev_error is None else _as_float(prev_error, 0.0)
        self._filtered_derivative = filtered_derivative


def _as_float(value: Any, default: float) -> float:
    """Best-effort conversion used when restoring persisted state."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
