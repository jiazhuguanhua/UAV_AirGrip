"""Project configuration for RP2040 vacuum pump controller."""

try:
    from machine import Pin  # type: ignore[import-not-found]
except ImportError:
    class Pin:  # type: ignore[no-redef]
        PULL_UP = 2

# GPIO definitions
CFG_PINS = (0, 1, 2, 3)
LED_POWER_PIN = 10
LED_PUMP_PIN = 11
LED_ATTACH_PIN = 12
KEY_START_PIN = 13
PUMP_CTRL_PIN = 14
KEY_STOP_PIN = 15
ADC_PIN = 26  # ADC0

# WS2812 single-pixel status indicator (independent from existing LEDs)
WS2812_PIN = 16
WS2812_LED_COUNT = 1

# RGB colors for three pump/attach states
# 1) pump off, 2) pump on + unattached, 3) pump on + attached
WS2812_COLOR_PUMP_OFF = (0, 0, 40)      # blue
WS2812_COLOR_PUMP_ON_FREE = (40, 18, 0)  # amber
WS2812_COLOR_PUMP_ON_ATTACHED = (0, 40, 0)  # green

# Optional debug UART (for printing hardware config code at boot)
DEBUG_UART_ID = 1
DEBUG_UART_BAUD = 115200
DEBUG_UART_TX_PIN = 4
DEBUG_UART_RX_PIN = 5

# ADC / sensor thresholds (voltage)
ADC_REF_VOLT = 3.3
ATTACH_ON_V = 2.0
ATTACH_OFF_V = 1.8

# Polling / timing
KEY_DEBOUNCE_MS = 35
SENSOR_SAMPLE_MS = 50
HEARTBEAT_MS = 1000
MAIN_LOOP_SLEEP_MS = 5

# NVM-like file (stored in MicroPython filesystem)
NV_STATE_FILE = "nv_state.json"

# Boot mode enum
BOOT_MODE_OFF = "OFF"
BOOT_MODE_ON = "ON"
BOOT_MODE_RESTORE = "RESTORE"
BOOT_MODE_VALUES = (BOOT_MODE_OFF, BOOT_MODE_ON, BOOT_MODE_RESTORE)

# Hardware encoding -> boot mode mapping (2 LSB of GPIO0-3 code)
HW_BOOT_MODE_MAP = {
    0: BOOT_MODE_OFF,
    1: BOOT_MODE_ON,
    2: BOOT_MODE_RESTORE,
    3: BOOT_MODE_RESTORE,
}

# Human-readable version
FW_VERSION = "1.0.0"

# Pin mode helper for low-active keys; enabling pull-up is harmless even if HW pull-up exists
KEY_PULL_MODE = Pin.PULL_UP
