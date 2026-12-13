"""Pure heating-curve model.

No Home Assistant imports: this module is unit-tested in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass

from .pid import clamp


@dataclass(frozen=True, slots=True)
class HeatingCurve:
    """Linear weather-compensation curve.

    Defaults mirror the existing AppDaemon app::

        base = 45.0 + (-2.4) * (outdoor - 13.0)

    which is the same as ``offset + slope * (reference_outdoor - outdoor)`` with
    ``slope = 2.4``, ``offset = 45.0`` and ``reference_outdoor = 13.0``.

    The curve is independent of the room target by default: the target is handled
    by the PID error. Set ``track_room_target`` to shift the curve with the room
    setpoint instead.
    """

    slope: float = 2.4
    offset: float = 45.0
    reference_outdoor: float = 13.0
    reference_room: float = 20.0
    track_room_target: bool = False
    flow_min: float = 40.0
    flow_max: float = 55.0

    def __post_init__(self) -> None:
        if self.slope < 0:
            raise ValueError("slope must be >= 0")
        if self.flow_min >= self.flow_max:
            raise ValueError("flow_min must be lower than flow_max")

    def raw_flow(
        self,
        outdoor_temperature: float,
        room_target: float | None = None,
    ) -> float:
        """Return the unclamped curve value.

        The AppDaemon app adds the PID correction to the unclamped curve and
        clamps only the final control setpoint; using this method keeps the
        control law identical.
        """
        raw = self.offset + self.slope * (self.reference_outdoor - outdoor_temperature)
        if self.track_room_target and room_target is not None:
            raw += room_target - self.reference_room
        return raw

    def flow(
        self,
        outdoor_temperature: float,
        room_target: float | None = None,
    ) -> float:
        """Return the curve flow setpoint, clamped to the configured limits."""
        return clamp(
            self.raw_flow(outdoor_temperature, room_target),
            self.flow_min,
            self.flow_max,
        )
