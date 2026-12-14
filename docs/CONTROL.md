# Control: PID, curve, weights and offsets

This page explains how the thermostat computes the flow setpoint and how to use the tuning
parameters. The defaults are those of the reference installation and match the original
AppDaemon controller.

## Control chain

```
T_outdoor ──► heating curve ──► base
                                   │
T_rooms   ──► weighted average ──► error ──► PID ──► correction
                                   │
                   CS = base + correction
                                   │
                   window penalty (if a window is open)
                                   │
                   clamp(flow_min, flow_max)
                                   │
                   ramp (tau, max rate)
                                   │
                   opentherm_gw.set_control_setpoint(CS)
```

The curve is the **feed-forward**: it estimates the flow setpoint from the outdoor temperature
alone. The PID is the **correction**: it adjusts the flow setpoint based on the real room
error.

---

## 1. Heating curve

### Formula

```
curve_flow = offset + slope × (T_reference − T_outdoor)
```

### Parameters

| Parameter | Default | Unit | Meaning |
|---|---:|---|---|
| `slope` | 2.4 | °C/°C | how many °C the flow rises per °C colder outside |
| `offset` | 45.0 | °C | flow when the outdoor temperature equals `T_reference` |
| `T_reference` | 13.0 | °C | curve anchor point (fixed in the code) |
| `flow_min` | 40.0 | °C | lower limit of the final CS |
| `flow_max` | 55.0 | °C | upper limit of the final CS |

The curve is computed **unclamped**; the clamp applies to the final CS after the PID
correction and the window penalty.

### Example with the current values

| Outdoor | Raw curve | Final CS after clamp |
|---:|---:|---:|
| 20 °C | 28.2 | 40.0 |
| 15 °C | 40.2 | 40.2 |
| 13 °C | 45.0 | 45.0 |
| 10 °C | 52.2 | 52.2 |
| 8 °C | 57.0 | 55.0 |
| 0 °C | 76.2 | 55.0 |

Below about 9 °C the curve saturates: beyond that point only `flow_max` matters. Above about
15 °C the curve is cut by `flow_min`.

### How to tune the curve

| Symptom | Action |
|---|---|
| House cold at every outdoor temperature | raise `offset` by 0.5–1 °C |
| House warm at every outdoor temperature | lower `offset` |
| Cold only when it is very cold outside | raise `slope` or `flow_max` |
| Warm only when it is very cold outside | lower `slope` or `flow_max` |
| Cold only when it is mild outside | raise `offset` |
| Warm only when it is mild outside | lower `offset` |
| Curve always saturated at the maximum | you are asking for more than `flow_max` |

Rules:

- change one parameter at a time;
- small steps (0.5 °C on the offset, 0.1–0.2 on the slope);
- wait at least half a day before judging;
- do not use the curve to chase fast oscillations: those belong to the PID.

---

## 2. PID

The controller uses a **positional** form with the derivative on the measurement:

```
error = target + offset_mean − T_mean

P = Kp × error
I = I + error × dt_min          (only while the gate is open, clamp ±20)
D = −(T_mean − T_mean_prev) / dt_min

correction = P + Ki × I + Kd × D
CS = base + correction
```

### Parameters

| Parameter | Default | Unit | Meaning |
|---|---:|---|---|
| `Kp` | 2.0 | °C/°C | immediate reaction to the error |
| `Ki` | 0.05 | 1/min | removes the persistent error |
| `Kd` | 0.0 | °C·min/°C | damps the changes; off by default |
| `dt` | 0.5 | min | control cycle (30 s) |
| `integral` | ±20 | °C·min | anti-windup limit |
| `ramp tau` | 20 | min | smoothing constant of the flow setpoint |
| `ramp max` | 1.0 | °C/min | maximum rate of change of the CS |

### Why the derivative is on the measurement

The derivative is computed on the **room temperature**, not on the error:

```
D = −(T_mean − T_mean_prev) / dt_min
```

That way a target change does not produce an artificial spike in the derivative term. With
`Kd = 0` the term is disabled anyway.

### Anti-windup

The integral accumulates **only while the gate is open** (the boiler is heating and is not
producing DHW) and is limited to ±20. When the boiler is idle or producing DHW, the integral
does not grow. This prevents the CS from "exploding" after a long pause.

### Ramp

The CS is not sent in steps:

```
alpha = 1 − exp(−dt_min / tau)
CS = CS_previous + (CS_target − CS_previous) × alpha
|CS − CS_previous| ≤ ramp_max × dt_min
```

The ramp starts from the actual CS read from the OTGW, not from zero.

### Control modes

| Mode | Base | Correction |
|---|---|---|
| `curve` | curve | none |
| `curve_pid` | curve | PID |
| `pid` | `pid_base_flow` (45 °C) | PID |

`curve_pid` is the normal mode: the curve does the heavy lifting, the PID corrects.

### How to tune the PID

| Symptom | Action |
|---|---|
| Wide, slow oscillation | reduce `Kp` |
| Overshoot after a target change | reduce `Kp`, possibly raise `Ki` carefully |
| Persistent error that does not settle | raise `Ki` little by little |
| Noisy or step-like flow setpoint | keep `Kd = 0`, raise the ramp `tau` |
| Integral always saturated | reduce `Ki` or check the curve |

The autotune available in the integration:

- fits a FOPDT model from the samples collected in `active`/`manual`;
- proposes `Kp`/`Ki` with IMC/lambda tuning;
- limits the change to ±30 % of the current values;
- **applies nothing automatically**: run `autotune` with `action: apply`.

---

## 3. Room weights

The mean temperature is not a plain average: every room has a weight.

```
T_mean = Σ (weight_i × T_i) / Σ weight_i
```

### What it means

- **Weight 1.0**: neutral room.
- **Weight 0**: room ignored completely (temperature and offset).
- **Weight 1.5–2.0**: the room dominates the average.
- **Weight 0.3–0.5**: the room barely counts.

### Example

| Room | Temperature | Weight |
|---|---:|---:|
| Master bedroom | 21.0 °C | 1.5 |
| Living room | 19.5 °C | 1.0 |
| Single bedroom | 22.0 °C | 0.5 |

```
T_mean = (21×1.5 + 19.5×1 + 22×0.5) / 3 = 20.67 °C
```

The master bedroom weighs 50 %, the living room 33 %, the single bedroom 17 %.

### How to choose the weights

- Main or most representative room: 1.2–1.5.
- Normal rooms: 1.0.
- Rarely used rooms, or rooms that must not influence the control: 0.3–0.5.
- Room to exclude: 0.
- Avoid extreme weights: above 2.0 the control effectively ignores the other rooms.

---

## 4. Room offsets

The offset is a **correction on the room target**, not on the measured temperature.

```
room_error = target + offset − T_room
```

The offset is weighted like the temperature:

```
offset_mean = Σ (weight_i × offset_i) / Σ weight_i
error = target + offset_mean − T_mean
```

### What it means

- **Positive offset**: the target for that room is higher → ask for more heat.
- **Negative offset**: lower target → ask for less heat.
- **Offset 0**: no correction.

### Example

Living room at 19.5 °C, weight 1.0, offset +0.5; master bedroom 21.0 °C, weight 1.5,
offset 0; single bedroom 22.0 °C, weight 0.5, offset 0.

```
offset_mean = (0×1.5 + 0.5×1 + 0×0.5) / 3 = 0.17
error = 21 + 0.17 − 20.67 = +0.50 °C
```

With `Kp = 2` the PID adds about +1 °C to the curve flow setpoint.

### How to use the offsets

| Situation | Offset |
|---|---|
| Room always 0.5 °C colder | +0.5 |
| Room always 1 °C colder | +1.0 |
| Room always 0.5 °C warmer | −0.5 |
| Room always 1 °C warmer | −1.0 |

Rules:

- steps of 0.5 °C;
- do not use the offset to compensate for a faulty sensor: calibrate or replace the sensor;
- an offset on a room with a high weight counts much more;
- if a room has weight 0, its offset is ignored too.

---

## 5. Curve, PID, weights and offsets: what to change

| Problem | Parameter to look at |
|---|---|
| House uniformly cold or warm | curve offset |
| Cold only when it is very cold outside | slope or flow max |
| Persistent error in one room | room offset |
| One room must count more | room weight |
| CS oscillation | Kp, ramp |
| Error that does not settle | Ki |
| Noise on the flow setpoint | Kd (usually 0), ramp |
| Flow setpoint always at the maximum | flow max, slope |
| Flow setpoint always at the minimum | flow min, offset |

## Sensors to watch

| Entity | What it shows |
|---|---|
| `sensor.opentherm_thermostat_curve_setpoint` | raw curve |
| `sensor.opentherm_thermostat_flow_setpoint` | curve + PID, after clamp and ramp |
| `sensor.opentherm_thermostat_raw_flow_setpoint` | CS before the ramp |
| `sensor.opentherm_gateway_otgw_control_setpoint` | actual CS read from the OTGW |
| `sensor.opentherm_thermostat_room_error` | weighted error |
| `sensor.opentherm_thermostat_room_temperature` | weighted average of the rooms |
| `sensor.opentherm_thermostat_pid_integral` | integral term |
| `sensor.opentherm_thermostat_boiler_modulation` | boiler modulation |

## Safety

- In `shadow` the integration computes but **writes nothing**.
- In `active` it writes the CS; when the gate closes it sends `CS=0`.
- If Home Assistant stops, the OTGW keeps the last override: keep an external failsafe
  (watchdog, physical thermostat or OTGW-side safeguard).
- Do not raise `flow_max` beyond the boiler and system limits.
- Do not use offsets or weights to hide faulty sensors or unheated rooms.
