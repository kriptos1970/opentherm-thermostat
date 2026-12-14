# OpenTherm Thermostat — project context

This file is the durable context for agents working in this repository. Read it before
changing code.

## What this project is

A Home Assistant **custom integration** that acts as a **modulating OpenTherm thermostat** for
a boiler connected through an **OTGW (OpenTherm Gateway)**.

It must:

1. drive the boiler through the existing `opentherm_gw` integration;
2. manage **CH** (central heating): enable/disable, override, limits;
3. implement a **heating curve** (weather compensation);
4. expose a single **`climate`** entity as the user interface;
5. support **PID autotuning / learning**;
6. be distributable **HACS-style**.

It is **not** an on/off thermostat: the output is a continuous **flow-temperature setpoint**
(OpenTherm control setpoint) and the boiler modulates to follow it.

## Architecture decision

**Option A — custom integration on top of `opentherm_gw`.** The gateway integration keeps
owning the serial/network connection to the OTGW. This integration calls `opentherm_gw.*`
services and reads its entities. It does **not** import `pyotgw` and does **not** open the
gateway port.

Alternatives rejected for now:

- **B**: own `pyotgw` and replace `opentherm_gw` (more power, much more work, conflict risk).
- **C**: an add-on that speaks OpenTherm to the boiler directly (replaces the OTGW; rejected).

## Verified facts about the existing installation (2026-12-12)

- `opentherm_gw` config entry (id `<gateway_entry_id>`), title "OpenTherm Gateway", loaded.
- Services used: `opentherm_gw.set_control_setpoint`, `set_central_heating_ovrd`,
  `set_max_modulation`, `set_outside_temperature`, `send_transparent_command`.
- **No `set_max_ch_setpoint` service** is exposed; verify the native OTGW command if needed.
- Existing command chain:

  ```
  AppDaemon "Riscaldamento AI"
     → script.riscaldamento_set_cs        (clamp mandata_min/max)
     → opentherm_gw.set_control_setpoint
     → pyotgw → OTGW → boiler
  ```

  Release: `script.riscaldamento_release_cs` → `set_control_setpoint(0)`.
- The AppDaemon app stores its state in HA helpers and keeps the PID integral **only in
  process memory** (lost on restart). It does not use `pyotgw`.
- Climate entities now present:
  - `climate.termostato_opentherm` — **`opentherm_gw`** platform, one per gateway. It mirrors
    the *thermostat side* of the bus: `current_temperature` is the room temperature reported
    by the thermostat, target is its room setpoint, `hvac_action` comes from boiler CH active
    + flame. `set_temperature` calls `gateway.set_room_setpoint()`, i.e. it overrides the room
    setpoint, **not** the flow setpoint. `hvac_mode` is fixed to `heat` and cannot be changed
    (the integration raises). It is a monitor + room-setpoint override, not a controller.
  - `climate.opentherm_gateway_otgw_thermostat` — **`mqtt`** platform (entry
    `<mqtt_entry_id>`, unique_id `otgw-<mac>-thermostat`), a separate MQTT-discovered
    device (likely the OTGW ESP firmware). It supports `off/heat/cool` and must be
    investigated before any cutover: it may also write to the gateway.
- Known tuning values: `Kp=2.0`, `Ki=0.05`, `Kd=0.0`, comfort band `0.5 °C`,
  flow limits `40–55 °C`, cycle ~60 s, watchdog 120 s.
- Modes used by the old app: `off`, `shadow`, `active`, `manual`
  (`input_select.riscaldamento_modalita`).

## Control design

The control law is a 1:1 port of the verified AppDaemon source:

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

- **Offset is added to the target**, not to the measured temperature.
- **Ki is per minute** (`0.05`), integral clamped to `±20`.
- **Derivative is on the measurement** (negative), not on the error.
- **Window penalty** is subtracted; it is not a release.
- **Ramp**: exponential `tau = 20 min` plus max `1 °C/min`, seeded from the actual CS.
- **Tick**: 30 s, aligned to `:00/:30` in the old app; 30 s in the integration.
- **Gate modes**:
  - `supervisory` (default, parity): follow the Netatmo boiler request; never write CH
    override; `CS=0` when the gate closes.
  - `full` (new): decide demand from the room error/comfort band and take over CH
    (`set_central_heating_ovrd`), excluding DHW.
- **Not used in control** (do not add them to parity): forecast, dew point, PMV/SET*.
  The old app logs/stores them but never feeds them into the CS formula.
- Integral and ramp state must be persisted with `RestoreEntity`/`Store`.
- Safety: `CS=0` at startup until valid data, `CS=0` on unload, DHW/fault → release.
- If HA itself is down, the OTGW keeps the last override. This is a known limitation;
  mitigate with the existing external watchdog / hardware failsafe.

## Room weights and offsets (implemented)

The controller uses a weighted average of the rooms:

```
T_media      = Σ (weight_i × T_i) / Σ weight_i
offset_medio = Σ (weight_i × offset_i) / Σ weight_i
error        = target + offset_medio − T_media
```

- **Weight** = how much a room contributes to the average. 1.0 is neutral; 0 excludes the
  room; 1.5–2.0 makes it dominate. A room with weight 0 is skipped entirely (temperature
  and offset).
- **Offset** = a bias added to the **room target**, not to the measured temperature.
  Positive offset asks for more heat for that room; negative asks for less. It is weighted
  like the temperature.
- Tuning: start all weights at 1.0 and offsets at 0.0; change one parameter at a time in
  small steps (0.1–0.5 weight, 0.5 °C offset). Watch `sensor...room_temperature` and
  `sensor...room_error`. Do not use offsets to hide a faulty sensor.
- Current live values: Matrimoniale weight 1.5; Salone, Singola, Tinello, Ingresso weight
  1.0; all offsets 0.0.

## Entity model (implemented)

- `climate.riscaldamento` — created as `climate.opentherm_thermostat`, renamed on the live
  instance. Target, current temperature, presets, `hvac_action` and attributes for CS,
  curve, PID terms, demand and error.
- `select.opentherm_thermostat_runtime_mode` (`off/shadow/active/manual`) and
  `select.opentherm_thermostat_control_mode` (`curve/curve_pid/pid`).
- 13 global `number` entities: Kp, Ki, Kd, comfort band, ramp tau, ramp max rate, curve
  slope, curve offset, flow min, flow max, window penalty, max modulation, manual flow.
- 10 room `number` entities: weight and offset for each of the five rooms.
- `sensor`: flow_setpoint, raw_flow_setpoint, curve_setpoint, pid_correction, room_error,
  room_temperature, pid_integral, boiler_modulation, outdoor_temperature,
  target_temperature, autotune_confidence.
- `binary_sensor`: heat_demand, window_open, dhw_active, boiler_fault.
- `button`: autotune_analyze, release_control_setpoint.
- Services: set_runtime_mode, set_control_mode, reset_pid, set_manual_flow, autotune
  (analyze/apply), release.
- Keep `climate.termostato_opentherm` as **read-only telemetry** (room temperature, room
  setpoint, flame/CH action): do not use it as the actuator and do not automate it.
- Investigate the MQTT `climate.opentherm_gateway_otgw_thermostat` before a cutover: if its
  firmware writes the control setpoint, it is a competing controller.

## Autotune design

Three levels; relay autotune is explicitly rejected for a house.

1. **Offline identification (default)**: fit FOPDT from history, derive gains with IMC/lambda.
   Suggestion only, no automatic write.
2. **Nightly adaptation (optional, off)**: RLS, max ±30 % change, versioned parameters,
   automatic rollback if RMSE degrades.
3. **Gain scheduling** by outdoor-temperature band (optional).

Pure-Python least squares; **no numpy/scipy dependency**.

## Repository conventions

- Python 3.13, Home Assistant custom integration under
  `custom_components/opentherm_thermostat/`.
- Pure control logic (`pid.py`, `curve.py`, `controller.py`, `autotune.py`) must **not**
  import Home Assistant, so it can be tested in isolation.
- Tests: `pytest`, under `tests/`, run with `python3 -m pytest`.
- Lint: `ruff` (config in `pyproject.toml`).
- No secrets, no real addresses, no API keys in the repo.
- Commit messages: imperative, scoped (e.g. `pid: add anti-windup clamp`).
- Deep-dive documentation: `docs/CONTROL.md` (English) for the curve, PID, weights and
  offsets.
- Documentation (README, `docs/`, code comments and docstrings) is written in **English**;
  Italian appears only in the `it.json` UI translation.
- Brand images live in `custom_components/opentherm_thermostat/brand/` (Home Assistant
  2026.3+ reads them locally). The `home-assistant/brands` repository no longer accepts
  brand icons for new custom integrations; do not open a PR there.
- Dashboard screenshots for the README live in `docs/images/`;
  `dashboard-controlli.png` and `dashboard-grafici.png` are rendered from the live views
  (sidebar and toolbar cropped, 1600 px wide).

## Current status

- [x] Repository skeleton, context, metadata.
- [x] Pure logic: PID, heating curve, thermostat controller, autotune (FOPDT + IMC).
- [x] AppDaemon source reviewed; controller corrected to match it 1:1.
- [x] Unit tests for the pure logic, including tick-by-tick parity with the old law.
- [x] Home Assistant wiring: config/options flow, coordinator, climate, number,
      select, sensor, binary_sensor, button, services, diagnostics.
- [x] Integration tests: config flow, shadow never writes, active writes and releases,
      manual mode uses the manual flow.
- [x] Replay CLI (`scripts/replay.py`) and parity test for the historical log.
- [x] Public GitHub repository and releases (`v0.1.0` through `v0.1.4`).
- [x] Local brand assets in `custom_components/opentherm_thermostat/brand/` (icon 256/512,
      logo 252/504, dark logo); `v0.1.4`.
- [x] HACS, Hassfest and CI validation green on the public repository.
- [x] Installed and configured on the live instance in `shadow`.
- [ ] Run the replay on the real `/share/riscaldamento/riscaldamento.db`.
- [ ] Compare in shadow, update the live files to 0.1.4, then activate.

## Live installation (2026-12-13)

- Config entry `<live_entry_id>`, loaded, `runtime_mode=shadow`, `gate_mode=supervisory`.
- 43 entities, none unavailable; `climate.opentherm_thermostat` renamed to
  `climate.riscaldamento`.
- Source entities:
  - target: `climate.camera_da_letto` (Netatmo)
  - outdoor: `sensor.weather_station_outdoor_module_temperatura`
  - boiler gate: `binary_sensor.modulating_thermostat_boiler`
  - DHW: `binary_sensor.opentherm_gateway_otgw_domestic_hot_water`
  - fault: `binary_sensor.opentherm_gateway_otgw_fault`
  - actual CS: `sensor.opentherm_gateway_otgw_control_setpoint`
  - diagnostics: flow/return/modulation/CH/flame from the OTGW
- Rooms: Matrimoniale (weight 1.5), Salone, Singola, Tinello, Ingresso (weight 1.0,
  offset 0).
- The live files are still **0.1.1**; `v0.1.3` fixes the HA 2026.12 climate deprecations
  and adds room editing to the options flow. Update the files before relying on options
  editing.
- In shadow, `gate_open=true`, `demand=true`, computed flow ~51 °C at 10.5 °C outdoor and
  21.5 °C target. Nothing was written to the boiler.
- Dashboard `caldaia-opentherm`: the view `panoramica` gained a **Termostato OpenTherm**
  grid section at the top (thermostat card + 24 h graph of CS calculated, CS real and flow).
  A new view/tab **Controlli** (`path: controlli`) uses Mushroom cards: a full-width
  **Panoramica** with a dynamic hero template card, six metric cards and six status cards;
  a two-column **Taratura** of Mushroom number sliders; a **Controllo e comandi** column
  with Mushroom select cards, autotune/release actions and a shadow/active note; and a
  full-width **Stanze** row with one Mushroom panel per room (current temperature,
  weight and offset, room icon) plus a summary card with total weight and average offset.
  Every number, select, diagnostic sensor and button exposed by the integration is
  reachable there.

## Historical data for replay and autotune

The old app writes SQLite to `/share/riscaldamento/riscaldamento.db`:

- `samples`: CS recommended/sent, outdoor, weighted temperature, error, flow, return,
  modulation, CH, flame, per-room JSON, reason.
- `events`: state changes.
- `phase1`: legacy SET* shadow (not used for control).
- `adaptation`: curve adaptation proposals and applied values.

Copy that database (or the CSV export) into the project before Phase 5. It is the
ground truth for parity tests and for the first FOPDT identification.

## Decisions (resolved)

- Linear heating curve.
- Release `CS=0` at zero demand.
- Climate entity `climate.riscaldamento`.
- Autotune suggestion only (explicit apply).
- Public HACS repository.
- Gate mode `supervisory` by default; `full` opt-in.
- Room weights/offsets exposed as number entities.

## Still open

1. MQTT `climate.opentherm_gateway_otgw_thermostat`: verify whether it writes the control
   setpoint and whether it must be disabled before activating.
2. Availability of `set_max_ch_setpoint` via `send_transparent_command`.
3. Update the live files from 0.1.1 to 0.1.3 and run the replay on the real
   `/share/riscaldamento/riscaldamento.db`.
4. Validate in shadow before switching to `active` and, later, `full`.

## Historical reference

The AppDaemon source (`apps.yaml` + `riscaldamento.py`) was reviewed on 2026-12-13 and the
controller matches it 1:1. The source is private and not committed; do not reintroduce its
helper-based state.

## Session handoff (2026-12-13)

- The OpenCode session lives in this directory (moved from the parent `OpenTherm` folder).
- Live integration: config entry loaded, `runtime_mode=shadow`, `gate_mode=supervisory`,
  five rooms; target `climate.camera_da_letto`, boiler gate
  `binary_sensor.modulating_thermostat_boiler`, DHW
  `binary_sensor.opentherm_gateway_otgw_domestic_hot_water`; climate renamed
  `climate.riscaldamento`.
- Dashboard `caldaia-opentherm`: view `panoramica` has the **Termostato OpenTherm** section
  (thermostat + 24 h graph); view `controlli` has the Mushroom controls tab.
- Repository is at `v0.1.3`, HACS/Hassfest/CI green. The live files are still **0.1.1**.
- Next actions: update the live files, copy `/share/riscaldamento/riscaldamento.db` for the
  replay, compare in shadow, then activate and later evaluate `full` gate mode.
