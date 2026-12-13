"""Runtime data and coordinator for the OpenTherm Thermostat integration."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .autotune import Sample, TuningSuggestion, suggest_tuning
from .const import (
    CONF_ACTUAL_FLOW_SENSOR,
    CONF_BOILER_STATUS,
    CONF_CH_SENSOR,
    CONF_COMFORT_BAND,
    CONF_CONTROL_MODE,
    CONF_DHW_SENSOR,
    CONF_FAULT_SENSOR,
    CONF_FLAME_SENSOR,
    CONF_FLOW_MAX,
    CONF_FLOW_MIN,
    CONF_FLOW_SENSOR,
    CONF_GATE_MODE,
    CONF_GATEWAY_ID,
    CONF_KD,
    CONF_KI,
    CONF_KP,
    CONF_MANUAL_FLOW,
    CONF_MAX_MODULATION,
    CONF_MODULATION_SENSOR,
    CONF_OFFSET,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_PRESET,
    CONF_RAMP_MAX_RATE,
    CONF_RAMP_TAU,
    CONF_RETURN_SENSOR,
    CONF_ROOMS,
    CONF_RUNTIME_MODE,
    CONF_SLOPE,
    CONF_TARGET_ENTITY,
    CONF_TARGET_TEMPERATURE,
    CONF_WINDOW_PENALTY,
    CONF_WINDOWS,
    CONTROL_MODE_CURVE_PID,
    CONTROL_MODES,
    DEFAULT_AUTOTUNE_MIN_SAMPLES,
    DEFAULT_COMFORT_BAND,
    DEFAULT_CURVE_OFFSET,
    DEFAULT_CURVE_REFERENCE_OUTDOOR,
    DEFAULT_CURVE_REFERENCE_ROOM,
    DEFAULT_CURVE_SLOPE,
    DEFAULT_FLOW_MAX,
    DEFAULT_FLOW_MIN,
    DEFAULT_GATEWAY_ID,
    DEFAULT_KD,
    DEFAULT_KI,
    DEFAULT_KP,
    DEFAULT_PID_BASE_FLOW,
    DEFAULT_PRESET,
    DEFAULT_RAMP_MAX_RATE,
    DEFAULT_RAMP_TAU,
    DEFAULT_SAMPLE_TIME,
    DEFAULT_TARGET_TEMPERATURE,
    DEFAULT_WINDOW_PENALTY,
    DOMAIN,
    GATE_MODE_FULL,
    GATE_MODE_SUPERVISORY,
    MODE_ACTIVE,
    MODE_MANUAL,
    MODE_OFF,
    MODE_SHADOW,
    MODES,
    PRESET_OFFSETS,
    PRESETS,
    SAMPLE_BUFFER_SIZE,
    STORAGE_SAVE_DELAY,
    STORAGE_VERSION,
    TARGET_MAX,
    TARGET_MIN,
)
from .controller import ControllerConfig, RoomInput, ThermostatController
from .curve import HeatingCurve
from .pid import PIDGains, clamp

_LOGGER = logging.getLogger(__name__)


@dataclass
class RoomSettings:
    """Per-room weight and target offset."""

    entity_id: str
    name: str
    weight: float = 1.0
    offset: float = 0.0


class ThermostatCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the configured entities and run one control cycle every 30 s."""

    def __init__(self, hass: HomeAssistant, runtime: RuntimeData) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SAMPLE_TIME),
        )
        self.runtime = runtime

    async def _async_update_data(self) -> dict[str, Any]:
        return await self.runtime.async_cycle()


class RuntimeData:
    """State shared by the integration's entities and services."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        data = {**entry.data, **entry.options}

        self.gateway_id: str = data.get(CONF_GATEWAY_ID, DEFAULT_GATEWAY_ID)
        self.gate_mode: str = data.get(CONF_GATE_MODE, GATE_MODE_SUPERVISORY)
        self.target_entity: str | None = data.get(CONF_TARGET_ENTITY)
        self.outdoor_entity: str | None = data.get(CONF_OUTDOOR_TEMPERATURE)
        self.boiler_status: str | None = data.get(CONF_BOILER_STATUS)
        self.dhw_sensor: str | None = data.get(CONF_DHW_SENSOR)
        self.fault_sensor: str | None = data.get(CONF_FAULT_SENSOR)
        self.actual_flow_sensor: str | None = data.get(CONF_ACTUAL_FLOW_SENSOR)
        self.flow_sensor: str | None = data.get(CONF_FLOW_SENSOR)
        self.return_sensor: str | None = data.get(CONF_RETURN_SENSOR)
        self.modulation_sensor: str | None = data.get(CONF_MODULATION_SENSOR)
        self.ch_sensor: str | None = data.get(CONF_CH_SENSOR)
        self.flame_sensor: str | None = data.get(CONF_FLAME_SENSOR)
        self.window_entities: list[str] = list(data.get(CONF_WINDOWS, []))

        self.rooms: list[RoomSettings] = []
        for entity_id in data.get(CONF_ROOMS, []):
            state = hass.states.get(entity_id)
            name = (
                state.attributes.get("friendly_name", entity_id)
                if state is not None
                else entity_id
            )
            self.rooms.append(RoomSettings(entity_id=entity_id, name=name))

        self.runtime_mode: str = data.get(CONF_RUNTIME_MODE, MODE_SHADOW)
        if self.runtime_mode not in MODES:
            self.runtime_mode = MODE_SHADOW
        self.control_mode: str = data.get(CONF_CONTROL_MODE, CONTROL_MODE_CURVE_PID)
        if self.control_mode not in CONTROL_MODES:
            self.control_mode = CONTROL_MODE_CURVE_PID
        self.base_target: float = float(
            data.get(CONF_TARGET_TEMPERATURE, DEFAULT_TARGET_TEMPERATURE)
        )
        self.preset: str = data.get(CONF_PRESET, DEFAULT_PRESET)
        if self.preset not in PRESETS:
            self.preset = DEFAULT_PRESET
        self.manual_flow: float = float(
            data.get(CONF_MANUAL_FLOW, DEFAULT_PID_BASE_FLOW)
        )

        self.kp = float(data.get(CONF_KP, DEFAULT_KP))
        self.ki = float(data.get(CONF_KI, DEFAULT_KI))
        self.kd = float(data.get(CONF_KD, DEFAULT_KD))
        self.slope = float(data.get(CONF_SLOPE, DEFAULT_CURVE_SLOPE))
        self.offset = float(data.get(CONF_OFFSET, DEFAULT_CURVE_OFFSET))
        self.flow_min = float(data.get(CONF_FLOW_MIN, DEFAULT_FLOW_MIN))
        self.flow_max = float(data.get(CONF_FLOW_MAX, DEFAULT_FLOW_MAX))
        self.comfort_band = float(data.get(CONF_COMFORT_BAND, DEFAULT_COMFORT_BAND))
        self.ramp_tau = float(data.get(CONF_RAMP_TAU, DEFAULT_RAMP_TAU))
        self.ramp_max_rate = float(
            data.get(CONF_RAMP_MAX_RATE, DEFAULT_RAMP_MAX_RATE)
        )
        self.window_penalty = float(
            data.get(CONF_WINDOW_PENALTY, DEFAULT_WINDOW_PENALTY)
        )
        self.max_modulation: int = int(data.get(CONF_MAX_MODULATION, -1))

        self.controller = self._build_controller()
        self.coordinator = ThermostatCoordinator(hass, self)
        self.store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )

        self.last_result = None
        self.last_error: str | None = None
        self.autotune_suggestion: TuningSuggestion | None = None
        self.samples: deque[Sample] = deque(maxlen=SAMPLE_BUFFER_SIZE)

        self._owns_gateway = False
        self._last_max_modulation: int | None = None
        self._cycle_count = 0

    # ------------------------------------------------------------------ setup

    async def async_setup(self) -> None:
        stored = await self.store.async_load()
        if stored:
            self._restore(stored)
        await self.coordinator.async_config_entry_first_refresh()
        self._schedule_save()

    async def async_unload(self) -> None:
        try:
            await self.async_release()
        finally:
            await self.store.async_save(self._data_to_save())

    # ------------------------------------------------------------------ cycle

    async def async_cycle(self) -> dict[str, Any]:
        now = time.time()
        outdoor = self._float_state(self.outdoor_entity)
        dhw = self._is_on(self.dhw_sensor)
        fault = self._is_on(self.fault_sensor)
        gate = self._gate(dhw)
        target = self._target()
        rooms = self._rooms()
        window_open = self._window_open()
        actual_flow = self._float_state(self.actual_flow_sensor)

        result = self.controller.update(
            rooms=rooms,
            target_temperature=target,
            outdoor_temperature=outdoor,
            now=now,
            gate=gate,
            runtime_mode=self.runtime_mode,
            manual_flow=self.manual_flow,
            window_open=window_open,
            dhw_active=dhw,
            boiler_fault=fault,
            actual_flow=actual_flow,
        )
        self.last_result = result

        try:
            await self._apply(result)
            self.last_error = None
        except Exception as err:  # noqa: BLE001 - keep the thermostat alive
            self.last_error = str(err)
            _LOGGER.warning("OpenTherm Thermostat service call failed: %s", err)
            try:
                await self.async_release(force=True)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Could not release the control setpoint")

        if (
            self.runtime_mode in (MODE_ACTIVE, MODE_MANUAL)
            and result.demand
            and result.room_temperature is not None
            and outdoor is not None
        ):
            self.samples.append(
                Sample(
                    timestamp=now,
                    room=result.room_temperature,
                    flow=result.flow_setpoint,
                    outdoor=outdoor,
                )
            )

        self._cycle_count += 1
        if self._cycle_count % 10 == 0:
            self._schedule_save()

        modulation = self._float_state(self.modulation_sensor)
        return {
            "result": result,
            "runtime_mode": self.runtime_mode,
            "control_mode": self.control_mode,
            "target": target,
            "outdoor": outdoor,
            "gate": gate,
            "dhw": dhw,
            "fault": fault,
            "window": window_open,
            "actual_flow": actual_flow,
            "flow": self._float_state(self.flow_sensor),
            "return": self._float_state(self.return_sensor),
            "modulation": modulation,
            "ch": self._is_on(self.ch_sensor),
            "flame": self._is_on(self.flame_sensor),
            "error": self.last_error,
        }

    async def _apply(self, result: Any) -> None:
        if self.runtime_mode == MODE_SHADOW:
            # Passive observation: never write while shadowing another controller.
            return
        if self.runtime_mode == MODE_OFF:
            await self.async_release()
            return

        if result.demand and result.flow_setpoint > 0:
            await self._set_cs(result.flow_setpoint)
            if self.gate_mode == GATE_MODE_FULL:
                await self._set_ch_override(True)
        else:
            await self.async_release()

        await self._apply_max_modulation()

    async def _apply_max_modulation(self) -> None:
        if self.max_modulation == self._last_max_modulation:
            return
        await self.hass.services.async_call(
            "opentherm_gw",
            "set_max_modulation",
            {"gateway_id": self.gateway_id, "level": int(self.max_modulation)},
            blocking=True,
        )
        self._last_max_modulation = self.max_modulation

    async def _set_cs(self, flow: float) -> None:
        await self.hass.services.async_call(
            "opentherm_gw",
            "set_control_setpoint",
            {"gateway_id": self.gateway_id, "temperature": round(float(flow), 1)},
            blocking=True,
        )
        self._owns_gateway = flow > 0

    async def _set_ch_override(self, enabled: bool) -> None:
        await self.hass.services.async_call(
            "opentherm_gw",
            "set_central_heating_ovrd",
            {"gateway_id": self.gateway_id, "ch_override": enabled},
            blocking=True,
        )

    async def async_release(self, force: bool = False) -> None:
        if not force and not self._owns_gateway:
            return
        try:
            await self._set_cs(0.0)
            if self.gate_mode == GATE_MODE_FULL:
                await self._set_ch_override(False)
        finally:
            self._owns_gateway = False

    # ---------------------------------------------------------------- setters

    async def async_set_runtime_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise HomeAssistantError(f"Unknown runtime mode: {mode}")
        self.runtime_mode = mode
        if mode in (MODE_OFF, MODE_SHADOW):
            # Leaving active/manual must not leave a stale override behind.
            await self.async_release()
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_control_mode(self, mode: str) -> None:
        if mode not in CONTROL_MODES:
            raise HomeAssistantError(f"Unknown control mode: {mode}")
        self.control_mode = mode
        self._rebuild_controller()
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_param(self, key: str, value: float) -> None:
        if key == "flow_min" and value >= self.flow_max:
            raise HomeAssistantError("flow_min must be lower than flow_max")
        if key == "flow_max" and value <= self.flow_min:
            raise HomeAssistantError("flow_max must be higher than flow_min")
        setattr(self, key, value)
        self._rebuild_controller()
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_gains(
        self, kp: float | None = None, ki: float | None = None, kd: float | None = None
    ) -> None:
        if kp is not None:
            self.kp = kp
        if ki is not None:
            self.ki = ki
        if kd is not None:
            self.kd = kd
        self.controller.set_gains(PIDGains(self.kp, self.ki, self.kd))
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_target(self, temperature: float) -> None:
        offset = PRESET_OFFSETS.get(self.preset, 0.0)
        self.base_target = clamp(temperature - offset, TARGET_MIN, TARGET_MAX)
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_preset(self, preset: str) -> None:
        if preset not in PRESETS:
            raise HomeAssistantError(f"Unknown preset: {preset}")
        self.preset = preset
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_manual_flow(self, flow: float) -> None:
        self.manual_flow = clamp(flow, self.flow_min, self.flow_max)
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_room_weight(self, entity_id: str, weight: float) -> None:
        for room in self.rooms:
            if room.entity_id == entity_id:
                room.weight = max(0.0, weight)
                break
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_set_room_offset(self, entity_id: str, offset: float) -> None:
        for room in self.rooms:
            if room.entity_id == entity_id:
                room.offset = offset
                break
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_reset_pid(self) -> None:
        self.controller.reset()
        self._schedule_save()
        await self.coordinator.async_refresh()

    async def async_autotune_analyze(self) -> TuningSuggestion:
        if len(self.samples) < DEFAULT_AUTOTUNE_MIN_SAMPLES:
            raise HomeAssistantError(
                f"Not enough samples: {len(self.samples)} < {DEFAULT_AUTOTUNE_MIN_SAMPLES}"
            )
        suggestion = suggest_tuning(
            list(self.samples),
            DEFAULT_SAMPLE_TIME,
            PIDGains(self.kp, self.ki, self.kd),
            min_samples=DEFAULT_AUTOTUNE_MIN_SAMPLES,
        )
        self.autotune_suggestion = suggestion
        self._schedule_save()
        await self.coordinator.async_refresh()
        return suggestion

    async def async_autotune_apply(
        self, kp: float | None = None, ki: float | None = None
    ) -> None:
        if kp is None or ki is None:
            if self.autotune_suggestion is None:
                raise HomeAssistantError("No autotune suggestion available")
            kp = self.autotune_suggestion.kp if kp is None else kp
            ki = self.autotune_suggestion.ki if ki is None else ki
        await self.async_set_gains(kp=kp, ki=ki)

    # --------------------------------------------------------------- internals

    @property
    def effective_target(self) -> float:
        return clamp(
            self.base_target + PRESET_OFFSETS.get(self.preset, 0.0),
            TARGET_MIN,
            TARGET_MAX,
        )

    @property
    def current_target(self) -> float:
        """Return the target currently used by the controller."""
        return self._target()

    def _build_controller(self) -> ThermostatController:
        curve = HeatingCurve(
            slope=self.slope,
            offset=self.offset,
            reference_outdoor=DEFAULT_CURVE_REFERENCE_OUTDOOR,
            reference_room=DEFAULT_CURVE_REFERENCE_ROOM,
            flow_min=self.flow_min,
            flow_max=self.flow_max,
        )
        config = ControllerConfig(
            curve=curve,
            gains=PIDGains(self.kp, self.ki, self.kd),
            flow_min=self.flow_min,
            flow_max=self.flow_max,
            comfort_band=self.comfort_band,
            gate_mode=self.gate_mode,
            control_mode=self.control_mode,
            ramp_tau=self.ramp_tau,
            ramp_max_rate=self.ramp_max_rate,
            window_penalty=self.window_penalty,
        )
        return ThermostatController(config)

    def _rebuild_controller(self) -> None:
        state = self.controller.export_state()
        self.controller = self._build_controller()
        self.controller.import_state(state)

    def _target(self) -> float:
        if self.gate_mode == GATE_MODE_SUPERVISORY and self.target_entity:
            value = self._float_attr(self.target_entity, "temperature")
            if value is not None:
                return value
        return self.effective_target

    def _gate(self, dhw: bool) -> bool:
        if self.gate_mode == GATE_MODE_FULL:
            return False
        boiler = self._is_on(self.boiler_status) if self.boiler_status else True
        preset = self._attr(self.target_entity, "preset_mode") if self.target_entity else None
        return boiler and not dhw and preset not in ("away", "frost_guard")

    def _rooms(self) -> list[RoomInput]:
        rooms: list[RoomInput] = []
        for room in self.rooms:
            temperature = self._float_state(room.entity_id)
            if temperature is None:
                continue
            rooms.append(
                RoomInput(
                    temperature=temperature,
                    weight=room.weight,
                    target_offset=room.offset,
                )
            )
        if not rooms and self.target_entity:
            temperature = self._float_attr(self.target_entity, "current_temperature")
            if temperature is not None:
                rooms.append(RoomInput(temperature=temperature))
        return rooms

    def _window_open(self) -> bool:
        return any(self._is_on(entity_id) for entity_id in self.window_entities)

    def _state(self, entity_id: str | None) -> Any:
        if not entity_id:
            return None
        return self.hass.states.get(entity_id)

    def _float_state(self, entity_id: str | None) -> float | None:
        state = self._state(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _float_attr(self, entity_id: str | None, attribute: str) -> float | None:
        value = self._attr(entity_id, attribute)
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _attr(self, entity_id: str | None, attribute: str) -> Any:
        state = self._state(entity_id)
        if state is None:
            return None
        return state.attributes.get(attribute)

    def _is_on(self, entity_id: str | None) -> bool:
        state = self._state(entity_id)
        return state is not None and state.state == "on"

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "runtime_mode": self.runtime_mode,
            "control_mode": self.control_mode,
            "base_target": self.base_target,
            "preset": self.preset,
            "manual_flow": self.manual_flow,
            "kp": self.kp,
            "ki": self.ki,
            "kd": self.kd,
            "slope": self.slope,
            "offset": self.offset,
            "flow_min": self.flow_min,
            "flow_max": self.flow_max,
            "comfort_band": self.comfort_band,
            "ramp_tau": self.ramp_tau,
            "ramp_max_rate": self.ramp_max_rate,
            "window_penalty": self.window_penalty,
            "max_modulation": self.max_modulation,
            "rooms": {
                room.entity_id: {"weight": room.weight, "offset": room.offset}
                for room in self.rooms
            },
            "controller": self.controller.export_state(),
            "samples": [
                {
                    "timestamp": sample.timestamp,
                    "room": sample.room,
                    "flow": sample.flow,
                    "outdoor": sample.outdoor,
                }
                for sample in list(self.samples)[-2000:]
            ],
        }

    def _restore(self, stored: dict[str, Any]) -> None:
        for key in (
            "kp",
            "ki",
            "kd",
            "slope",
            "offset",
            "flow_min",
            "flow_max",
            "comfort_band",
            "ramp_tau",
            "ramp_max_rate",
            "window_penalty",
            "manual_flow",
            "base_target",
        ):
            if key in stored:
                setattr(self, key, float(stored[key]))
        if stored.get("runtime_mode") in MODES:
            self.runtime_mode = stored["runtime_mode"]
        if stored.get("control_mode") in CONTROL_MODES:
            self.control_mode = stored["control_mode"]
        if stored.get("preset") in PRESETS:
            self.preset = stored["preset"]
        if "max_modulation" in stored:
            self.max_modulation = int(stored["max_modulation"])

        room_state = stored.get("rooms", {})
        for room in self.rooms:
            saved = room_state.get(room.entity_id, {})
            room.weight = float(saved.get("weight", room.weight))
            room.offset = float(saved.get("offset", room.offset))

        self.controller = self._build_controller()
        controller_state = stored.get("controller")
        if isinstance(controller_state, dict):
            self.controller.import_state(controller_state)

        samples = stored.get("samples", [])
        self.samples = deque(
            (
                Sample(
                    timestamp=float(item["timestamp"]),
                    room=float(item["room"]),
                    flow=float(item["flow"]),
                    outdoor=float(item["outdoor"]),
                )
                for item in samples
                if isinstance(item, dict) and "timestamp" in item
            ),
            maxlen=SAMPLE_BUFFER_SIZE,
        )

    def _schedule_save(self) -> None:
        self.store.async_delay_save(self._data_to_save, STORAGE_SAVE_DELAY)
