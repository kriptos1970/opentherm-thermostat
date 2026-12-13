#!/usr/bin/env python3
"""Replay the AppDaemon SQLite log through the new controller.

Example:

    python scripts/replay.py /share/riscaldamento/riscaldamento.db

The script expects the ``samples`` table written by the old app and prints the
MAE/RMSE between its ``cs_rec`` column and the new controller output.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components"))

from opentherm_thermostat.const import (  # noqa: E402
    DEFAULT_COMFORT_BAND,
    DEFAULT_CURVE_OFFSET,
    DEFAULT_CURVE_SLOPE,
    DEFAULT_FLOW_MAX,
    DEFAULT_FLOW_MIN,
    DEFAULT_KD,
    DEFAULT_KI,
    DEFAULT_KP,
    DEFAULT_RAMP_MAX_RATE,
    DEFAULT_RAMP_TAU,
    DEFAULT_WINDOW_PENALTY,
    MODE_ACTIVE,
    MODE_MANUAL,
    MODE_OFF,
    MODE_SHADOW,
)
from opentherm_thermostat.controller import ControllerConfig  # noqa: E402
from opentherm_thermostat.curve import HeatingCurve  # noqa: E402
from opentherm_thermostat.pid import PIDGains  # noqa: E402
from opentherm_thermostat.replay import ReplaySample, replay  # noqa: E402

MODE_MAP = {
    "active": MODE_ACTIVE,
    "manual": MODE_MANUAL,
    "shadow": MODE_SHADOW,
    "off": MODE_OFF,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="path to riscaldamento.db")
    parser.add_argument("--limit", type=int, default=0, help="max samples (0 = all)")
    parser.add_argument("--start", type=str, default=None, help="ISO timestamp lower bound")
    parser.add_argument("--end", type=str, default=None, help="ISO timestamp upper bound")
    parser.add_argument("--kp", type=float, default=DEFAULT_KP)
    parser.add_argument("--ki", type=float, default=DEFAULT_KI)
    parser.add_argument("--kd", type=float, default=DEFAULT_KD)
    parser.add_argument("--slope", type=float, default=DEFAULT_CURVE_SLOPE)
    parser.add_argument("--offset", type=float, default=DEFAULT_CURVE_OFFSET)
    parser.add_argument("--flow-min", type=float, default=DEFAULT_FLOW_MIN)
    parser.add_argument("--flow-max", type=float, default=DEFAULT_FLOW_MAX)
    parser.add_argument("--comfort-band", type=float, default=DEFAULT_COMFORT_BAND)
    parser.add_argument("--window-penalty", type=float, default=DEFAULT_WINDOW_PENALTY)
    parser.add_argument("--ramp-tau", type=float, default=DEFAULT_RAMP_TAU)
    parser.add_argument("--ramp-max-rate", type=float, default=DEFAULT_RAMP_MAX_RATE)
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="write a CSV with new/reference setpoints",
    )
    return parser.parse_args()


def load_samples(args: argparse.Namespace) -> list[ReplaySample]:
    query = (
        "SELECT ts, mode, gate, cs_rec, t_out, t_weighted, error, reason "
        "FROM samples"
    )
    conditions: list[str] = []
    parameters: list[str] = []
    if args.start:
        conditions.append("ts >= ?")
        parameters.append(args.start)
    if args.end:
        conditions.append("ts <= ?")
        parameters.append(args.end)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY ts"
    if args.limit:
        query += " LIMIT ?"
        parameters.append(str(args.limit))

    with sqlite3.connect(args.database) as connection:
        rows = connection.execute(query, parameters).fetchall()

    samples: list[ReplaySample] = []
    for ts, mode, gate, cs_rec, t_out, t_weighted, error, reason in rows:
        if cs_rec is None or t_out is None or t_weighted is None:
            continue
        target = 21.0 if error is None else t_weighted + float(error)
        samples.append(
            ReplaySample(
                timestamp=float(ts.timestamp()) if hasattr(ts, "timestamp") else 0.0,
                room=float(t_weighted),
                outdoor=float(t_out),
                target=float(target),
                gate=bool(gate),
                reference=float(cs_rec),
                window=bool(reason and "finestra" in str(reason)),
                mode=MODE_MAP.get(str(mode), MODE_ACTIVE),
            )
        )
    return samples


def main() -> int:
    args = parse_args()
    if not args.database.exists():
        print(f"Database not found: {args.database}", file=sys.stderr)
        return 1

    samples = load_samples(args)
    if not samples:
        print("No usable samples found.", file=sys.stderr)
        return 1

    config = ControllerConfig(
        curve=HeatingCurve(
            slope=args.slope,
            offset=args.offset,
            flow_min=args.flow_min,
            flow_max=args.flow_max,
        ),
        gains=PIDGains(kp=args.kp, ki=args.ki, kd=args.kd),
        flow_min=args.flow_min,
        flow_max=args.flow_max,
        comfort_band=args.comfort_band,
        window_penalty=args.window_penalty,
        ramp_tau=args.ramp_tau,
        ramp_max_rate=args.ramp_max_rate,
    )
    result = replay(samples, config)

    print(f"samples: {result.count}")
    print(f"MAE:     {result.mae:.3f} °C")
    print(f"RMSE:    {result.rmse:.3f} °C")
    print(f"max:     {result.max_error:.3f} °C")

    if args.csv:
        with args.csv.open("w", encoding="utf-8") as handle:
            handle.write("new,reference\n")
            for new, reference in result.pairs:
                handle.write(f"{new:.3f},{reference:.3f}\n")
        print(f"CSV written to {args.csv}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
