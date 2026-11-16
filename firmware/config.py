"""Project configuration for RP2040 vacuum pump controller."""

try:
    from machine import Pin  # type: ignore[import-not-found]
except ImportError:
    class Pin:  # type: ignore[no-redef]
        PULL_UP = 2

# GPIO definitions
CFG_PINS = (0, 1, 2, 3)
LED_SUCTION_PIN = 10
LED_RELEASE_PIN = 11
LED_ATTACH_PIN = 12
LED_SERIAL_PIN = 25
KEY_START_PIN = 13
PUMP_CTRL_PIN = 14
VALVE_CTRL_PIN = 4  # Low during suction, high during release.
KEY_STOP_PIN = 15
ADC_PIN = 26  # ADC0

# ADC / sensor thresholds: vacuum makes the sensor voltage fall.
ADC_REF_VOLT = 3.3
ATTACH_ON_V = 1.8  # At or below: attached.
ATTACH_OFF_V = 2.0  # At or above: detached; retain state between thresholds.

# Polling / timing
KEY_DEBOUNCE_MS = 35
SENSOR_SAMPLE_MS = 50
HEARTBEAT_MS = 1000
MAIN_LOOP_SLEEP_MS = 5
USB_RX_MAX_CHARS = 256  # Bound work per loop so partial/long frames cannot block keys.
USB_FRAME_MAX_CHARS = 512
SERIAL_LINK_TIMEOUT_MS = 1000

# NVM-like file (stored in MicroPython filesystem)
NV_STATE_FILE = "nv_state.json"

# Boot mode enum
BOOT_MODE_OFF = "OFF"
BOOT_MODE_ON = "ON"
BOOT_MODE_RESTORE = "RESTORE"
BOOT_MODE_VALUES = (BOOT_MODE_OFF, BOOT_MODE_ON, BOOT_MODE_RESTORE)

# Hardware encoding -> boot mode mapping (2 LSB of GPIO0-3 code)
HW_BOOT_MODE_MAP = {
    0: BOOT_MODE_RESTORE,
    1: BOOT_MODE_ON,
    2: BOOT_MODE_RESTORE,
    3: BOOT_MODE_RESTORE,
}

# Human-readable version
FW_VERSION = "1.2T.1"

# Pin mode helper for low-active keys; enabling pull-up is harmless even if HW pull-up exists
KEY_PULL_MODE = Pin.PULL_UP
