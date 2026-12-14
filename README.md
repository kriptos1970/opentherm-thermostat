# OpenTherm Thermostat

A Home Assistant custom integration that turns Home Assistant into a **modulating OpenTherm
thermostat** for a boiler connected through an **OTGW** (OpenTherm Gateway).

[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Hassfest](https://github.com/kriptos1970/opentherm-thermostat/actions/workflows/hassfest.yml/badge.svg)](https://github.com/kriptos1970/opentherm-thermostat/actions/workflows/hassfest.yml)
[![CI](https://github.com/kriptos1970/opentherm-thermostat/actions/workflows/ci.yml/badge.svg)](https://github.com/kriptos1970/opentherm-thermostat/actions/workflows/ci.yml)

> Status: **0.1.x, shadow-first**. The control law is a 1:1 port of a working AppDaemon
> controller and is covered by unit and integration tests, but it has not yet been run on a
> live boiler by this project. Start in `shadow` and observe before switching to `active`.

## Why

Most Home Assistant thermostats are on/off. OpenTherm can do better: the thermostat sends a
continuous flow-temperature setpoint and the boiler modulates its burner to follow it. This
integration owns that setpoint, adds a weather-compensation curve, a PI(D) correction on the
room temperature, CH management, and an offline autotune.

## Dashboard

Every control and diagnostic is a normal entity, so the UI is plain Lovelace. The reference
dashboard keeps the boiler on one screen:

![Controlli: the reference dashboard for the integration](docs/images/dashboard-controlli.png)

The **Controlli** view shows, top to bottom:

- **Panoramica** — live thermostat state (computed and actual CS, curve, room error, flow,
  modulation) and plant status (demand, window, fault, DHW, target, weighted room temperature).
- **Taratura** — PID gains, comfort band, ramp, curve, flow limits, window penalty and manual
  flow as sliders.
- **Controllo e comandi** — runtime and control mode, autotune analysis and confidence, and the
  release action.
- **Stanze** — one panel per room with temperature, weight and offset, plus the totals.

The cards are [Mushroom](https://github.com/piitaya/lovelace-mushroom) cards on the
`caldaia-opentherm` dashboard; the screenshot comes from the live installation in `shadow`
mode, so `CS calcolato` and `CS reale` differ.

### Grafici

![Grafici: 24-hour statistics for the rooms, outside and boiler](docs/images/dashboard-grafici.png)

The **Grafici** view adds 24-hour hourly statistics for the rooms, the outside, heating, domestic
hot water and flue gas, one card per entity.

## How it works

```
gate   = boiler_on AND NOT dhw AND preset NOT IN (away, frost_guard)   # supervisory
error  = Σ wᵢ (target + offsetᵢ - Tᵢ) / Σ wᵢ
base   = 45.0 - 2.4 * (T_outdoor - 13.0)
I     += error * dt_min            (only while the gate is open)
D      = -(T_weighted - T_prev) / dt_min
CS     = base + Kp*error + Ki*I + Kd*D
CS    -= window_penalty            (if a window is open)
CS     = 0                         (if the gate is closed)
CS     = clamp(CS, flow_min, flow_max) if CS > 0 else 0
```

The result is sent with `opentherm_gw.set_control_setpoint`. The integration never writes
OpenTherm frames itself; the official `opentherm_gw` integration keeps owning the gateway.

### Gate modes

- **`supervisory`** (default): follows the existing thermostat/boiler request. It only
  replaces the flow setpoint while the boiler is already heating, and releases (`CS=0`) when
  the request stops. It never writes the CH override. This is the behaviour of the original
  AppDaemon controller.
- **`full`**: the integration decides the heat demand from the room error and comfort band
  and takes over central heating (`set_central_heating_ovrd`), excluding DHW. Use this only
  after the supervisory mode has been validated.

### Runtime modes

`off` · `shadow` · `active` · `manual`

- `shadow` computes everything and exposes the sensors, but **never writes** to the gateway.
  This is the default and the safe way to compare against an existing controller.
- `active` writes the control setpoint.
- `manual` writes a fixed flow setpoint.
- `off` releases the setpoint if the integration owns it.

## Installation

### HACS (recommended)

1. HACS → Integrations → ⋮ → **Custom repositories**.
2. Add `https://github.com/kriptos1970/opentherm-thermostat` with category **Integration**.
3. Install **OpenTherm Thermostat** and restart Home Assistant.

### Manual

Copy `custom_components/opentherm_thermostat` into your Home Assistant `config/custom_components`
folder and restart.

## Configuration

Settings → Devices & Services → **Add integration** → **OpenTherm Thermostat**.

| Field | What it is |
|---|---|
| Gateway ID | The `opentherm_gw` gateway ID (usually `otgw`) |
| Gate mode | `supervisory` or `full` |
| Target climate | Existing climate whose target temperature is followed in supervisory mode |
| Outdoor temperature | Sensor used by the heating curve |
| Boiler status | Binary sensor that says the boiler is heating (Netatmo in the original setup) |
| DHW active | Binary sensor for domestic hot water; blocks CH control |
| Boiler fault | Optional fault binary sensor; releases the setpoint |
| Actual control setpoint | Optional sensor used to seed the ramp |
| Flow / return / modulation / CH / flame | Optional diagnostic sensors |
| Window sensors | Any `binary_sensor` or `input_boolean` that is `on` when a window is open |
| Room temperature sensors | One or more sensors used in the weighted average |

The `climate` entity is created as `climate.opentherm_thermostat`; rename it to
`climate.riscaldamento` if you prefer. Tuning values are exposed as `number` entities, and
the mode selectors as `select` entities.

## First run

1. Finish the config flow and leave the runtime mode at **shadow**.
2. Check `sensor.opentherm_thermostat_flow_setpoint`, `..._curve_setpoint`,
   `..._room_error` and the climate attributes.
3. Compare the computed setpoint with the existing controller for a few days.
4. Switch `select.opentherm_thermostat_runtime_mode` to **active** only when the comparison
   is satisfactory.
5. For the full-thermostat behaviour, change the gate mode to **full** in the integration
   options, verify that DHW still takes priority, then activate.

## Documentation

- [Controllo: PID, curva, pesi e offset](docs/CONTROLLO.md) — scheda di approfondimento in
  italiano su come viene calcolata la mandata: formula della curva, parametri, PID,
  anti-windup, rampa, pesi delle stanze e offset.

## Services

- `opentherm_thermostat.set_runtime_mode` — `off`, `shadow`, `active`, `manual`
- `opentherm_thermostat.set_control_mode` — `curve`, `curve_pid`, `pid`
- `opentherm_thermostat.set_manual_flow` — fixed flow for manual mode
- `opentherm_thermostat.reset_pid`
- `opentherm_thermostat.autotune` — `analyze` or `apply`
- `opentherm_thermostat.release` — send `CS=0` immediately

All services accept an optional `entry_id`.

## Autotune

The integration keeps a local sample buffer while in `active`/`manual` mode. The
**Autotune analyze** button fits a first-order-plus-dead-time model and proposes PI gains
with IMC/lambda tuning, bounded to ±30 % of the current values. It never applies them
automatically; applying is an explicit `autotune` service call with `action: apply`.

The old AppDaemon SQLite log can be replayed before the cutover:

```sh
python scripts/replay.py /share/riscaldamento/riscaldamento.db --csv /tmp/replay.csv
```

## Safety

This software commands a real boiler.

- Start in `shadow`; it never writes.
- `active` writes `opentherm_gw.set_control_setpoint`; when the gate closes it writes `0`.
- If Home Assistant stops, the OTGW keeps the last override. Keep an independent failsafe
  (the existing watchdog, the physical thermostat, or an OTGW-side safeguard).
- The integration does not control domestic hot water.
- Do not use `full` gate mode until the supervisory behaviour has been validated on your
  installation.

## Development

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
ruff check .
```

The pure control logic (`pid.py`, `curve.py`, `controller.py`, `autotune.py`, `replay.py`)
has no Home Assistant imports and is tested in isolation. Integration tests use
`pytest-homeassistant-custom-component` with mocked `opentherm_gw` services.

## License

MIT © 2026 Maurizio Antonio Sicoli
