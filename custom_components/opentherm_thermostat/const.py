"""Constants for the OpenTherm Thermostat integration."""

from __future__ import annotations

DOMAIN = "opentherm_thermostat"
NAME = "OpenTherm Thermostat"
VERSION = "0.1.2"

# Control loop (values from the existing AppDaemon app)
DEFAULT_SAMPLE_TIME = 30.0  # seconds between ticks
DEFAULT_SAMPLE_TIME_MINUTES = 0.5
DEFAULT_FLOW_MIN = 40.0
DEFAULT_FLOW_MAX = 55.0
DEFAULT_COMFORT_BAND = 0.5
DEFAULT_PID_BASE_FLOW = 45.0
DEFAULT_CORRECTION_MIN = -1000.0
DEFAULT_CORRECTION_MAX = 1000.0
DEFAULT_INTEGRAL_MIN = -20.0
DEFAULT_INTEGRAL_MAX = 20.0

# Heating curve: base = 45.0 - 2.4 * (outdoor - 13.0)
DEFAULT_CURVE_SLOPE = 2.4
DEFAULT_CURVE_OFFSET = 45.0
DEFAULT_CURVE_REFERENCE_OUTDOOR = 13.0
DEFAULT_CURVE_REFERENCE_ROOM = 20.0

# PID (Ki is per minute, matching the AppDaemon implementation)
DEFAULT_KP = 2.0
DEFAULT_KI = 0.05
DEFAULT_KD = 0.0
DEFAULT_DERIVATIVE_FILTER = 0.0

# Ramp and window
DEFAULT_RAMP_TAU = 20.0  # minutes
DEFAULT_RAMP_MAX_RATE = 1.0  # °C per minute
DEFAULT_WINDOW_PENALTY = 10.0

# Control modes
CONTROL_MODE_CURVE = "curve"
CONTROL_MODE_CURVE_PID = "curve_pid"
CONTROL_MODE_PID = "pid"
CONTROL_MODES = (CONTROL_MODE_CURVE, CONTROL_MODE_CURVE_PID, CONTROL_MODE_PID)

# Gate modes
GATE_MODE_SUPERVISORY = "supervisory"
GATE_MODE_FULL = "full"
GATE_MODES = (GATE_MODE_SUPERVISORY, GATE_MODE_FULL)

# Runtime modes (parity with the old AppDaemon app)
MODE_OFF = "off"
MODE_SHADOW = "shadow"
MODE_ACTIVE = "active"
MODE_MANUAL = "manual"
MODES = (MODE_OFF, MODE_SHADOW, MODE_ACTIVE, MODE_MANUAL)

# Autotune
DEFAULT_AUTOTUNE_MAX_DELAY_STEPS = 10
DEFAULT_AUTOTUNE_MIN_SAMPLES = 60
DEFAULT_AUTOTUNE_MAX_RELATIVE_CHANGE = 0.30

# Config entry keys
CONF_GATEWAY_ID = "gateway_id"
CONF_GATE_MODE = "gate_mode"
CONF_TARGET_ENTITY = "target_entity"
CONF_OUTDOOR_TEMPERATURE = "outdoor_temperature"
CONF_BOILER_STATUS = "boiler_status"
CONF_DHW_SENSOR = "dhw_sensor"
CONF_FAULT_SENSOR = "fault_sensor"
CONF_ACTUAL_FLOW_SENSOR = "actual_flow_sensor"
CONF_FLOW_SENSOR = "flow_sensor"
CONF_RETURN_SENSOR = "return_sensor"
CONF_MODULATION_SENSOR = "modulation_sensor"
CONF_CH_SENSOR = "ch_sensor"
CONF_FLAME_SENSOR = "flame_sensor"
CONF_ROOMS = "rooms"
CONF_WINDOWS = "windows"
CONF_RUNTIME_MODE = "runtime_mode"
CONF_CONTROL_MODE = "control_mode"
CONF_TARGET_TEMPERATURE = "target_temperature"
CONF_MANUAL_FLOW = "manual_flow"
CONF_MAX_MODULATION = "max_modulation"
CONF_PRESET = "preset"
CONF_KP = "kp"
CONF_KI = "ki"
CONF_KD = "kd"
CONF_SLOPE = "slope"
CONF_OFFSET = "offset"
CONF_FLOW_MIN = "flow_min"
CONF_FLOW_MAX = "flow_max"
CONF_COMFORT_BAND = "comfort_band"
CONF_RAMP_TAU = "ramp_tau"
CONF_RAMP_MAX_RATE = "ramp_max_rate"
CONF_WINDOW_PENALTY = "window_penalty"

DEFAULT_GATEWAY_ID = "otgw"
DEFAULT_TARGET_TEMPERATURE = 21.0
TARGET_MIN = 5.0
TARGET_MAX = 30.0
DEFAULT_PRESET = "comfort"
PRESETS = ("comfort", "eco", "away", "boost")
PRESET_OFFSETS = {"comfort": 0.0, "eco": -2.0, "away": -4.0, "boost": 2.0}

PLATFORMS = ["climate", "number", "sensor", "select", "binary_sensor", "button"]

# Services
SERVICE_SET_RUNTIME_MODE = "set_runtime_mode"
SERVICE_SET_CONTROL_MODE = "set_control_mode"
SERVICE_RESET_PID = "reset_pid"
SERVICE_SET_MANUAL_FLOW = "set_manual_flow"
SERVICE_AUTOTUNE = "autotune"
SERVICE_RELEASE = "release"

# Storage
STORAGE_VERSION = 1
STORAGE_SAVE_DELAY = 60
SAMPLE_BUFFER_SIZE = 5000
