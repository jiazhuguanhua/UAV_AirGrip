"""RP2040 vacuum pump controller (MicroPython).

Features:
- USB CDC line protocol for host control/status
- Startup resistor encoding read from GPIO0-3 (internal pull-up enabled)
- LED indicators for suction/release/attach state
- ADC-based attach detection with hysteresis
- Debounced keys for local start/stop control
- Pump control through GPIO14 (N-MOS low-side switch)
"""

import json
import os
import sys
try:
    import uselect  # type: ignore[import-not-found]
except ImportError:
    import select as _select

    class _CompatPoll:
        def __init__(self):
            self._objs = []

        def register(self, obj, _mask=None):
            self._objs.append(obj)

        def poll(self, timeout_ms=0):
            timeout_s = (timeout_ms / 1000.0) if timeout_ms else 0
            rlist, _, _ = _select.select(self._objs, [], [], timeout_s)
            return [(x, 1) for x in rlist]

    class _UselectCompat:
        POLLIN = 1

        @staticmethod
        def poll():
            return _CompatPoll()

    uselect = _UselectCompat()  # type: ignore[no-redef]

try:
    import utime  # type: ignore[import-not-found]
except ImportError:
    import time as _time

    class _UTimeCompat:
        @staticmethod
        def ticks_ms():
            return int(_time.monotonic() * 1000)

        @staticmethod
        def ticks_diff(a, b):
            return a - b

        @staticmethod
        def sleep_ms(ms):
            _time.sleep(ms / 1000.0)

    utime = _UTimeCompat()  # type: ignore[no-redef]

try:
    from machine import ADC, Pin  # type: ignore[import-not-found]
except ImportError:
    class Pin:  # type: ignore[no-redef]
        IN = 0
        OUT = 1
        PULL_UP = 2

        def __init__(self, *_args, **_kwargs):
            self._v = _kwargs.get("value", 0)

        def value(self, v=None):
            if v is None:
                return self._v
            self._v = v
            return self._v

    class ADC:  # type: ignore[no-redef]
        def __init__(self, *_args, **_kwargs):
            pass

        def read_u16(self):
            return 0

import config
from lib.protocol import encode_frame, parse_frame, parse_kv_payload


class DebouncedButton:
    """Simple time-based debouncer for a digital input pin."""

    def __init__(self, pin_obj, active_low=True, debounce_ms=35):
        self.pin = pin_obj
        self.active_low = active_low
        self.debounce_ms = debounce_ms
        self._last_raw = self.pin.value()
        self._stable = self._last_raw
        self._changed_at = utime.ticks_ms()

    def _is_pressed_level(self, level):
        return level == 0 if self.active_low else level == 1

    def is_pressed(self):
        return self._is_pressed_level(self._stable)

    def update(self):
        """Return True once when a valid press edge is detected."""
        now = utime.ticks_ms()
        raw = self.pin.value()

        if raw != self._last_raw:
            self._last_raw = raw
            self._changed_at = now
            return False

        if raw != self._stable:
            if utime.ticks_diff(now, self._changed_at) >= self.debounce_ms:
                prev = self._stable
                self._stable = raw
                return (not self._is_pressed_level(prev)) and self._is_pressed_level(self._stable)

        return False


class VacuumController:
    def __init__(self):
        # Establish release outputs before initializing other peripherals.
        self.pump = Pin(config.PUMP_CTRL_PIN, Pin.OUT, value=0)
        self.valve = Pin(config.VALVE_CTRL_PIN, Pin.OUT, value=1)
        # Hardware config inputs: internal pull-up enabled, resistor to GND means logical 1.
        self.cfg_pins = [Pin(p, Pin.IN, Pin.PULL_UP) for p in config.CFG_PINS]

        # LED outputs (active-high).
        self.led_suction = Pin(config.LED_SUCTION_PIN, Pin.OUT, value=0)
        self.led_release = Pin(config.LED_RELEASE_PIN, Pin.OUT, value=1)
        self.led_attach = Pin(config.LED_ATTACH_PIN, Pin.OUT, value=0)
        self.led_serial = Pin(config.LED_SERIAL_PIN, Pin.OUT, value=0)

        # Keys are low-active.
        self.key_start = DebouncedButton(
            Pin(config.KEY_START_PIN, Pin.IN, config.KEY_PULL_MODE),
            active_low=True,
            debounce_ms=config.KEY_DEBOUNCE_MS,
        )
        self.key_stop = DebouncedButton(
            Pin(config.KEY_STOP_PIN, Pin.IN, config.KEY_PULL_MODE),
            active_low=True,
            debounce_ms=config.KEY_DEBOUNCE_MS,
        )

        self.adc = ADC(config.ADC_PIN)

        # Runtime state
        self.hw_cfg_code = self._read_hw_cfg_code()
        self.hw_boot_mode = config.HW_BOOT_MODE_MAP[self.hw_cfg_code & 0x03]

        self._nv_saved = False
        self.nv_state = self._load_nv_state()
        self.boot_mode = self.nv_state.get("boot_mode", self.hw_boot_mode)
        if self.boot_mode not in config.BOOT_MODE_VALUES:
            self.boot_mode = self.hw_boot_mode

        self.pump_on = False
        self.attach_state = False
        self.last_voltage = 0.0
        self.last_raw = 0
        self.start_ms = utime.ticks_ms()

        self._last_sensor_sample = 0
        self._last_heartbeat = 0
        self._rx_buffer = ""
        self._rx_discard = False
        self._last_link_ms = None

        # USB CDC input polling
        self.poll = uselect.poll()
        self.poll.register(sys.stdin, uselect.POLLIN)

        self._apply_boot_mode()
        self._announce_startup()

    def _read_hw_cfg_code(self):
        code = 0
        for i, pin in enumerate(self.cfg_pins):
            # Pin low means resistor present -> encoded bit is 1.
            bit = 1 if pin.value() == 0 else 0
            code |= (bit << i)
        return code

    def _load_nv_state(self):
        default_state = {"boot_mode": self.hw_boot_mode, "last_pump_on": False}
        try:
            with open(config.NV_STATE_FILE, "r") as f:
                data = json.loads(f.read())
            if not isinstance(data, dict):
                return default_state
            if "boot_mode" not in data:
                data["boot_mode"] = default_state["boot_mode"]
            if "last_pump_on" not in data:
                data["last_pump_on"] = default_state["last_pump_on"]
            self._nv_saved = True
            return data
        except Exception:
            return default_state

    def _save_nv_state(self):
        tmp = config.NV_STATE_FILE + ".tmp"
        payload = {
            "boot_mode": self.boot_mode,
            "last_pump_on": bool(self.pump_on),
        }
        if self._nv_saved and payload == self.nv_state:
            return True
        try:
            with open(tmp, "w") as f:
                f.write(json.dumps(payload))
            # MicroPython rename replaces the target; CPython/Windows uses replace.
            getattr(os, "replace", os.rename)(tmp, config.NV_STATE_FILE)
            self.nv_state = payload
            self._nv_saved = True
            return True
        except Exception:
            return False

    def _apply_boot_mode(self):
        if self.boot_mode == config.BOOT_MODE_ON:
            self.set_pump(True)
        elif self.boot_mode == config.BOOT_MODE_RESTORE:
            self.set_pump(bool(self.nv_state.get("last_pump_on", False)))
        else:
            self.set_pump(False)

    def _announce_startup(self):
        self.send_event(
            "BOOT",
            "fw=%s;cfg=0x%X;boot_mode=%s" % (config.FW_VERSION, self.hw_cfg_code, self.boot_mode),
        )

    def set_pump(self, on):
        self.pump_on = bool(on)
        if self.pump_on:
            self.valve.value(0)
            self.pump.value(1)
        else:
            self.pump.value(0)
            self.valve.value(1)
        self.led_suction.value(1 if self.pump_on else 0)
        self.led_release.value(0 if self.pump_on else 1)
        self._save_nv_state()

    def sample_sensor(self):
        raw = self.adc.read_u16()
        voltage = (raw / 65535.0) * config.ADC_REF_VOLT

        self.last_raw = raw
        self.last_voltage = voltage

        prev = self.attach_state
        if not self.attach_state and voltage <= config.ATTACH_ON_V:
            self.attach_state = True
        elif self.attach_state and voltage >= config.ATTACH_OFF_V:
            self.attach_state = False

        self.led_attach.value(1 if self.attach_state else 0)

        if self.attach_state != prev:
            state_text = "ATTACHED" if self.attach_state else "DETACHED"
            self.send_event("ATTACH", "state=%s;%s" % (state_text, self.status_payload()))

    def system_state(self):
        if not self.pump_on:
            return "RELEASE"
        return "SUCTION_ATTACHED" if self.attach_state else "SUCTION_FREE"

    def update_serial_indicator(self):
        connected = self._last_link_ms is not None and utime.ticks_diff(
            utime.ticks_ms(), self._last_link_ms
        ) < config.SERIAL_LINK_TIMEOUT_MS
        self.led_serial.value(1 if connected else 0)

    def uptime_ms(self):
        return utime.ticks_diff(utime.ticks_ms(), self.start_ms)

    def status_payload(self):
        return (
            "fw=%s;cfg=0x%X;boot_mode=%s;pump=%d;attach=%d;v=%.3f;raw=%d;uptime_ms=%d"
            ";valve=%d;system_state=%s;attach_on_v=%.3f;attach_off_v=%.3f;serial_link=%d"
            % (
                config.FW_VERSION,
                self.hw_cfg_code,
                self.boot_mode,
                1 if self.pump_on else 0,
                1 if self.attach_state else 0,
                self.last_voltage,
                self.last_raw,
                self.uptime_ms(),
                self.valve.value(),
                self.system_state(),
                config.ATTACH_ON_V,
                config.ATTACH_OFF_V,
                self.led_serial.value(),
            )
        )

    def send_line(self, line):
        sys.stdout.write(line)

    def send_response(self, seq, code, payload=""):
        full_payload = "code=%s" % code
        if payload:
            full_payload += ";" + payload
        self.send_line(encode_frame(seq, "RSP", full_payload))

    def send_event(self, event_name, payload=""):
        full_payload = "name=%s" % event_name
        if payload:
            full_payload += ";" + payload
        self.send_line(encode_frame("0", "EVT", full_payload))

    def _read_usb_lines(self):
        lines = []
        # Read only available characters; readline() can block on a partial frame.
        for _ in range(config.USB_RX_MAX_CHARS):
            if not self.poll.poll(0):
                break
            try:
                char = sys.stdin.read(1)
            except Exception:
                break
            if not char:
                break
            if char == "\n":
                if self._rx_buffer and not self._rx_discard:
                    lines.append(self._rx_buffer)
                self._rx_buffer = ""
                self._rx_discard = False
            elif not self._rx_discard:
                self._rx_buffer += char
                if len(self._rx_buffer) > config.USB_FRAME_MAX_CHARS:
                    self._rx_buffer = ""
                    self._rx_discard = True
        return lines

    def handle_command(self, line):
        ok, parsed = parse_frame(line)
        if not ok:
            self.send_response("0", "ERR", "reason=%s" % parsed)
            return
        if not isinstance(parsed, dict):
            self.send_response("0", "ERR", "reason=PARSE_TYPE")
            return

        seq = parsed["seq"]
        cmd = parsed["cmd"]
        payload = parsed["payload"]
        kv = parse_kv_payload(payload)

        if cmd == "SET_LINK":
            connected = kv.get("connected", "")
            if connected not in ("0", "1"):
                self.send_response(seq, "ERR", "reason=BAD_LINK")
                return
            self._last_link_ms = utime.ticks_ms() if connected == "1" else None
            self.update_serial_indicator()
            self.send_response(seq, "OK", "serial_link=%d" % self.led_serial.value())
            return

        if cmd == "PING":
            self.send_response(seq, "OK", "pong=1;" + self.status_payload())
            return

        if cmd == "GET_STATUS":
            self.send_response(seq, "OK", self.status_payload())
            return

        if cmd == "GET_CONFIG":
            self.send_response(
                seq,
                "OK",
                "cfg=0x%X;hw_boot_mode=%s;sw_boot_mode=%s"
                % (self.hw_cfg_code, self.hw_boot_mode, self.boot_mode),
            )
            return

        if cmd == "PUMP_ON":
            self.set_pump(True)
            self.send_response(seq, "OK", self.status_payload())
            self.send_event("PUMP", "state=ON;" + self.status_payload())
            return

        if cmd == "PUMP_OFF":
            self.set_pump(False)
            self.send_response(seq, "OK", self.status_payload())
            self.send_event("PUMP", "state=OFF;" + self.status_payload())
            return

        if cmd == "SET_BOOT_MODE":
            mode = kv.get("mode", "").upper()
            if mode not in config.BOOT_MODE_VALUES:
                self.send_response(seq, "ERR", "reason=BAD_MODE")
                return
            self.boot_mode = mode
            saved = self._save_nv_state()
            self.send_response(seq, "OK" if saved else "ERR", "boot_mode=%s;saved=%d" % (self.boot_mode, 1 if saved else 0))
            return

        if cmd == "SAVE_STATE":
            saved = self._save_nv_state()
            self.send_response(seq, "OK" if saved else "ERR", "saved=%d" % (1 if saved else 0))
            return

        if cmd == "HELP":
            self.send_response(
                seq,
                "OK",
                "cmd=PING,GET_STATUS,GET_CONFIG,PUMP_ON,PUMP_OFF,SET_BOOT_MODE,SAVE_STATE,SET_LINK,HELP",
            )
            return

        self.send_response(seq, "ERR", "reason=UNKNOWN_CMD")

    def poll_keys(self):
        start = self.key_start.update()
        stop = self.key_stop.update()
        if stop:
            self.set_pump(False)
            self.send_event("KEY", "key=STOP;" + self.status_payload())
            self.send_event("PUMP", "state=OFF;" + self.status_payload())
        elif start and not self.key_stop.is_pressed():
            self.set_pump(True)
            self.send_event("KEY", "key=START;" + self.status_payload())
            self.send_event("PUMP", "state=ON;" + self.status_payload())

    def run(self):
        while True:
            now = utime.ticks_ms()
            self.update_serial_indicator()

            if utime.ticks_diff(now, self._last_sensor_sample) >= config.SENSOR_SAMPLE_MS:
                self._last_sensor_sample = now
                self.sample_sensor()

            for line in self._read_usb_lines():
                self.handle_command(line)

            self.poll_keys()

            if utime.ticks_diff(now, self._last_heartbeat) >= config.HEARTBEAT_MS:
                self._last_heartbeat = now
                self.send_event("HEARTBEAT", self.status_payload())

            utime.sleep_ms(config.MAIN_LOOP_SLEEP_MS)


if __name__ == "__main__":
    controller = VacuumController()
    controller.run()
