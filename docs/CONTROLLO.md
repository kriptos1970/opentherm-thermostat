# Controllo: PID, curva, pesi e offset

Questa scheda spiega come il termostato calcola la mandata e come usare i parametri di
taratura. I valori predefiniti sono quelli dell’installazione di riferimento e sono gli
stessi usati dal controller AppDaemon originale.

## Catena di controllo

```
T_esterna ──► curva climatica ──► base
                                    │
T_stanze ──► media pesata ──► errore ──► PID ──► correzione
                                    │
                    CS = base + correzione
                                    │
                    penalità finestra (se aperta)
                                    │
                    clamp(mandata_min, mandata_max)
                                    │
                    rampa (tau, velocità massima)
                                    │
                    opentherm_gw.set_control_setpoint(CS)
```

La curva è il **feed-forward**: stima la mandata dalla sola temperatura esterna.
Il PID è la **correzione**: aggiusta la mandata in base all’errore reale delle stanze.

---

## 1. Curva di riscaldamento

### Formula

```
mandata_curva = offset + pendenza × (T_riferimento − T_esterna)
```

### Parametri

| Parametro | Default | Unità | Significato |
|---|---:|---|---|
| `pendenza` | 2.4 | °C/°C | di quanti °C sale la mandata per ogni °C in meno all’esterno |
| `offset` | 45.0 | °C | mandata quando l’esterna è uguale a `T_riferimento` |
| `T_riferimento` | 13.0 | °C | punto di ancoraggio della curva (fisso nel codice) |
| `mandata_min` | 40.0 | °C | limite inferiore del CS finale |
| `mandata_max` | 55.0 | °C | limite superiore del CS finale |

La curva viene calcolata **non clampsata**; il clamp si applica al CS finale dopo la
correzione PID e la penalità finestra.

### Esempio con i valori attuali

| Esterna | Curva grezza | CS finale dopo clamp |
|---:|---:|---:|
| 20 °C | 28.2 | 40.0 |
| 15 °C | 40.2 | 40.2 |
| 13 °C | 45.0 | 45.0 |
| 10 °C | 52.2 | 52.2 |
| 8 °C | 57.0 | 55.0 |
| 0 °C | 76.2 | 55.0 |

Sotto circa 9 °C la curva è satura: oltre quel punto conta solo `mandata_max`.
Sopra circa 15 °C la curva è tagliata da `mandata_min`.

### Come tarare la curva

| Sintomo | Azione |
|---|---|
| Casa fredda a tutte le temperature | aumenta `offset` di 0.5–1 °C |
| Casa calda a tutte le temperature | diminuisci `offset` |
| Freddo solo con esterno molto freddo | aumenta `pendenza` o `mandata_max` |
| Caldo solo con esterno molto freddo | diminuisci `pendenza` o `mandata_max` |
| Freddo solo con esterno mite | aumenta `offset` |
| Caldo solo con esterno mite | diminuisci `offset` |
| Curva sempre satura al massimo | stai chiedendo più di `mandata_max` |

Regole:
- muovi un parametro alla volta;
- passi piccoli (0.5 °C sull’offset, 0.1–0.2 sulla pendenza);
- aspetta almeno mezza giornata prima di giudicare;
- non usare la curva per inseguire oscillazioni veloci: quelle sono del PID.

---

## 2. PID

Il controller usa una forma **posizionale** con derivata sulla misura:

```
errore = target + offset_medio − T_media

P = Kp × errore
I = I + errore × dt_min          (solo a gate aperto, clamp ±20)
D = −(T_media − T_media_prec) / dt_min

correzione = P + Ki × I + Kd × D
CS = base + correzione
```

### Parametri

| Parametro | Default | Unità | Significato |
|---|---:|---|---|
| `Kp` | 2.0 | °C/°C | reazione immediata all’errore |
| `Ki` | 0.05 | 1/min | elimina l’errore persistente |
| `Kd` | 0.0 | °C·min/°C | smorza le variazioni; di default è spento |
| `dt` | 0.5 | min | ciclo di controllo (30 s) |
| `integrale` | ±20 | °C·min | limite anti-windup |
| `rampa tau` | 20 | min | costante di smoothing della mandata |
| `rampa max` | 1.0 | °C/min | velocità massima di variazione del CS |

### Perché la derivata è sulla misura

La derivata è calcolata sulla **temperatura della stanza**, non sull’errore:

```
D = −(T_media − T_media_prec) / dt_min
```

Così un cambio di target non produce un picco artificiale nel termine derivativo.
Con `Kd = 0` il termine è comunque disattivato.

### Anti-windup

L’integrale si accumula **solo quando il gate è aperto** (il boiler sta scaldando e non è
in ACS) ed è limitato a ±20. Quando la caldaia è ferma o in ACS, l’integrale non cresce.
Questo evita che il CS “esploda” dopo una lunga pausa.

### Rampa

Il CS non viene inviato a gradini:

```
alpha = 1 − exp(−dt_min / tau)
CS = CS_precedente + (CS_target − CS_precedente) × alpha
|CS − CS_precedente| ≤ rampa_max × dt_min
```

La rampa parte dal CS reale letto dall’OTGW, non da zero.

### Modalità di controllo

| Modalità | Base | Correzione |
|---|---|---|
| `curve` | curva | nessuna |
| `curve_pid` | curva | PID |
| `pid` | `pid_base_flow` (45 °C) | PID |

`curve_pid` è la modalità normale: la curva fa il lavoro grosso, il PID corregge.

### Come tarare il PID

| Sintomo | Azione |
|---|---|
| Oscillazione ampia e lenta | riduci `Kp` |
| Overshoot dopo un cambio target | riduci `Kp`, eventualmente aumenta `Ki` con cautela |
| Errore persistente che non si azzera | aumenta `Ki` poco alla volta |
| Mandata rumorosa o a scatti | lascia `Kd = 0`, aumenta la rampa `tau` |
| Integrale sempre saturo | riduci `Ki` o controlla la curva |

L’autotune disponibile nell’integrazione:
- stima un modello FOPDT dai campioni raccolti in `active`/`manual`;
- propone `Kp`/`Ki` con IMC/lambda;
- limita la variazione al ±30 % dei valori correnti;
- **non applica nulla automaticamente**: serve `autotune` con `action: apply`.

---

## 3. Pesi delle stanze

La temperatura media non è una media semplice: ogni stanza ha un peso.

```
T_media = Σ (peso_i × T_i) / Σ peso_i
```

### Cosa significa

- **Peso 1.0**: stanza neutra.
- **Peso 0**: stanza ignorata completamente (temperatura e offset).
- **Peso 1.5–2.0**: la stanza domina la media.
- **Peso 0.3–0.5**: la stanza conta poco.

### Esempio

| Stanza | Temperatura | Peso |
|---|---:|---:|
| Matrimoniale | 21.0 °C | 1.5 |
| Salone | 19.5 °C | 1.0 |
| Singola | 22.0 °C | 0.5 |

```
T_media = (21×1.5 + 19.5×1 + 22×0.5) / 3 = 20.67 °C
```

La Matrimoniale pesa il 50 %, il Salone il 33 %, la Singola il 17 %.

### Come scegliere i pesi

- Stanza principale o più rappresentativa: 1.2–1.5.
- Stanze normali: 1.0.
- Stanze poco usate o che non devono influenzare: 0.3–0.5.
- Stanza da escludere: 0.
- Evita pesi estremi: oltre 2.0 il controllo ignora di fatto le altre stanze.

---

## 4. Offset delle stanze

L’offset è un **correttivo sul target della stanza**, non sulla temperatura misurata.

```
errore_stanza = target + offset − T_stanza
```

L’offset viene pesato come la temperatura:

```
offset_medio = Σ (peso_i × offset_i) / Σ peso_i
errore = target + offset_medio − T_media
```

### Cosa significa

- **Offset positivo**: per quella stanza il target è più alto → chiedi più calore.
- **Offset negativo**: target più basso → chiedi meno calore.
- **Offset 0**: nessuna correzione.

### Esempio

Salone a 19.5 °C, peso 1.0, offset +0.5; Matrimoniale 21.0 °C, peso 1.5, offset 0;
Singola 22.0 °C, peso 0.5, offset 0.

```
offset_medio = (0×1.5 + 0.5×1 + 0×0.5) / 3 = 0.17
errore = 21 + 0.17 − 20.67 = +0.50 °C
```

Con `Kp = 2` il PID aggiunge circa +1 °C alla mandata della curva.

### Come usare gli offset

| Situazione | Offset |
|---|---|
| Stanza sempre più fredda di 0.5 °C | +0.5 |
| Stanza sempre più fredda di 1 °C | +1.0 |
| Stanza sempre più calda di 0.5 °C | −0.5 |
| Stanza sempre più calda di 1 °C | −1.0 |

Regole:
- passi da 0.5 °C;
- non usare l’offset per compensare un sensore guasto: calibra o sostituisci il sensore;
- un offset su una stanza con peso alto conta molto di più;
- se una stanza ha peso 0, anche il suo offset viene ignorato.

---

## 5. Curve, PID, pesi e offset: chi fa cosa

| Problema | Parametro da guardare |
|---|---|
| Casa fredda/calda in modo uniforme | offset curva |
| Freddo solo con esterno rigido | pendenza o mandata max |
| Errore persistente su una stanza | offset stanza |
| Una stanza deve contare di più | peso stanza |
| Oscillazione del CS | Kp, rampa |
| Errore che non si azzera | Ki |
| Rumore sulla mandata | Kd (di solito 0), rampa |
| Mandata sempre al massimo | mandata max, pendenza |
| Mandata sempre al minimo | mandata min, offset |

## Sensori da guardare

| Entità | Cosa mostra |
|---|---|
| `sensor.opentherm_thermostat_curve_setpoint` | curva grezza |
| `sensor.opentherm_thermostat_flow_setpoint` | curva + PID, dopo clamp e rampa |
| `sensor.opentherm_thermostat_raw_flow_setpoint` | CS prima della rampa |
| `sensor.opentherm_gateway_otgw_control_setpoint` | CS reale letto dall’OTGW |
| `sensor.opentherm_thermostat_room_error` | errore pesato |
| `sensor.opentherm_thermostat_room_temperature` | media pesata stanze |
| `sensor.opentherm_thermostat_pid_integral` | termine integrale |
| `sensor.opentherm_thermostat_boiler_modulation` | modulazione caldaia |

## Sicurezza

- In `shadow` l’integrazione calcola ma **non scrive** nulla.
- In `active` scrive il CS; quando il gate si chiude invia `CS=0`.
- Se Home Assistant si ferma, l’OTGW mantiene l’ultimo override: serve un failsafe
  esterno (watchdog, termostato fisico o protezione lato OTGW).
- Non alzare `mandata_max` oltre i limiti della caldaia e dell’impianto.
- Non usare offset o pesi per mascherare sensori guasti o stanze non riscaldate.
