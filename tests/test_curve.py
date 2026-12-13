from __future__ import annotations

import pytest
from opentherm_thermostat.curve import HeatingCurve


def test_default_curve_values() -> None:
    curve = HeatingCurve()
    assert curve.flow(13.0) == pytest.approx(45.0)
    assert curve.flow(10.0) == pytest.approx(52.2)
    assert curve.flow(15.0) == pytest.approx(40.2)


def test_curve_clamps() -> None:
    curve = HeatingCurve()
    assert curve.flow(0.0) == pytest.approx(55.0)
    assert curve.flow(20.0) == pytest.approx(40.0)


def test_curve_can_track_room_target() -> None:
    curve = HeatingCurve(track_room_target=True)
    assert curve.flow(13.0, room_target=22.0) == pytest.approx(47.0)
    assert curve.flow(13.0, room_target=18.0) == pytest.approx(43.0)


def test_curve_ignores_room_target_by_default() -> None:
    curve = HeatingCurve()
    assert curve.flow(13.0, room_target=25.0) == pytest.approx(45.0)


def test_curve_validation() -> None:
    with pytest.raises(ValueError):
        HeatingCurve(slope=-1.0)
    with pytest.raises(ValueError):
        HeatingCurve(flow_min=60.0, flow_max=40.0)
