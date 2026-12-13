# OpenTherm Thermostat

A Home Assistant custom integration that turns Home Assistant into a **modulating OpenTherm
thermostat** for a boiler connected through an **OTGW** (OpenTherm Gateway).

> Status: early development. The control logic (PID, heating curve, autotune) is implemented
> and tested; the Home Assistant wiring is in progress. Do not use it on a live boiler yet.

## Why

Most HA thermostats are on/off. OpenTherm can do better: the thermostat sends a continuous
flow-temperature setpoint and the boiler modulates its burner to follow it. This integration
owns that setpoint, adds a weather-compensation curve, a PI(D) correction on the room
temperature, CH management, and an offline autotune.

## Design

- Runs **on top of** the official `opentherm_gw` integration; it does not open the gateway
  port itself.
- One `climate` entity is the interface.
- `flow = clamp(curve(outdoor) + PID(room error), flow_min, flow_max)`.
- Separate curve / curve+PID / PID modes.
- Safety: flow setpoint released (`0`) at startup without valid data, on unload, and when
  there is no demand.

## Installation (once released)

1. HACS → Integrations → custom repository `https://github.com/kriptos1970/opentherm-thermostat`.
2. Install **OpenTherm Thermostat**, restart Home Assistant.
3. Settings → Devices & Services → Add integration → **OpenTherm Thermostat**.
4. Select the OTGW gateway, the room sensors, and the outdoor sensor.

## Development

```sh
python3 -m pytest
ruff check .
```

The pure control logic lives in `custom_components/opentherm_thermostat/` and has no Home
Assistant imports, so it can be tested without a running instance.

## Safety

This software commands a real boiler. Read `AGENTS.md` before changing the control path.
There is no guarantee against a stuck override if Home Assistant stops; keep an independent
failsafe (the existing watchdog, the physical thermostat, or an OTGW-side safeguard).

## License

MIT © 2026 Maurizio Antonio Sicoli
