"""Desktop regression tests; no board connection or hardware writes."""

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "firmware"))
import config
import main as firmware
from lib.protocol import crc16_modbus, encode_frame, parse_frame


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = pathlib.Path(self.temp.name) / "nv_state.json"
        self.state_patch = patch.object(config, "NV_STATE_FILE", str(self.state_path))
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.poll_patch = patch.object(firmware.uselect, "poll")
        self.poll_patch.start()
        self.addCleanup(self.poll_patch.stop)

    def controller(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return firmware.VacuumController()

    def test_leds_follow_suction_and_release(self):
        ctrl = self.controller()
        for on in (True, False, True):
            ctrl.set_pump(on)
            self.assertEqual(ctrl.pump.value(), int(on))
            self.assertEqual(ctrl.valve.value(), int(not on))
            self.assertEqual(ctrl.led_suction.value(), int(on))
            self.assertEqual(ctrl.led_release.value(), int(not on))

    def test_sensor_hysteresis_independent_of_pump(self):
        ctrl = self.controller()
        for pump in (False, True):
            ctrl.set_pump(pump)
            for voltage, attached in (
                (3.1, False), (1.9, False), (1.35, True),
                (1.9, True), (2.1, False), (1.9, False),
            ):
                ctrl.adc.read_u16 = lambda v=voltage: round(v / config.ADC_REF_VOLT * 65535)
                with contextlib.redirect_stdout(io.StringIO()):
                    ctrl.sample_sensor()
                self.assertEqual(ctrl.attach_state, attached)
                self.assertEqual(ctrl.led_attach.value(), int(attached))

    def test_restore_last_pump_state_by_default(self):
        self.assertEqual(config.HW_BOOT_MODE_MAP[0], config.BOOT_MODE_RESTORE)
        self.state_path.write_text(json.dumps({"last_pump_on": True}), encoding="utf-8")
        ctrl = self.controller()
        self.assertEqual(ctrl.boot_mode, config.BOOT_MODE_RESTORE)
        self.assertTrue(ctrl.pump_on)
        ctrl.set_pump(False)
        self.assertFalse(self.controller().pump_on)

    def test_explicit_boot_modes_are_preserved(self):
        for mode, expected in (("OFF", False), ("ON", True), ("RESTORE", True)):
            self.state_path.write_text(json.dumps({"boot_mode": mode, "last_pump_on": True}))
            self.assertEqual(self.controller().pump_on, expected)

    def test_old_pump_commands_and_bad_crc(self):
        ctrl = self.controller()
        ctrl.send_line = lambda line: responses.append(line)
        responses = []
        ctrl.handle_command(encode_frame("7", "PUMP_ON"))
        self.assertTrue(ctrl.pump_on)
        self.assertEqual(parse_frame(responses[0])[1]["seq"], "7")
        ctrl.handle_command("@8|PUMP_OFF||0000\n")
        self.assertTrue(ctrl.pump_on)
        self.assertIn("reason=BAD_CRC", responses[-1])
        ctrl.handle_command(encode_frame("9", "PUMP_OFF"))
        self.assertFalse(ctrl.pump_on)

    def test_crc_known_vector(self):
        self.assertEqual(crc16_modbus(b"123456789"), 0x4B37)

    def test_button_bounce_and_hold(self):
        pin = firmware.Pin(13, value=1)
        with patch.object(firmware.utime, "ticks_ms", return_value=0) as clock:
            button = firmware.DebouncedButton(pin, debounce_ms=35)
            for now, level, pressed in (
                (1, 0, False), (10, 1, False), (20, 0, False),
                (54, 0, False), (55, 0, True), (100, 0, False),
                (101, 1, False), (136, 1, False),
                (140, 0, False), (175, 0, True),
            ):
                clock.return_value = now
                pin.value(level)
                self.assertEqual(button.update(), pressed, (now, level))

    def test_three_states_and_independent_led3(self):
        ctrl = self.controller()
        for pump, attached, expected in (
            (True, False, "SUCTION_FREE"), (True, True, "SUCTION_ATTACHED"),
            (False, True, "RELEASE"), (False, False, "RELEASE"),
        ):
            ctrl.set_pump(pump)
            ctrl.adc.read_u16 = lambda: 0 if attached else 50000
            with contextlib.redirect_stdout(io.StringIO()):
                ctrl.sample_sensor()
            self.assertEqual(ctrl.system_state(), expected)
            self.assertEqual(ctrl.led_attach.value(), int(attached))

    def test_sensor_threshold_boundaries_and_events(self):
        ctrl = self.controller()
        ctrl.set_pump(True)
        frames = []
        ctrl.send_line = frames.append
        # Align the boundaries to ADC codes, avoiding floating-point rounding.
        with patch.object(config, "ATTACH_ON_V", 1800 / 65535.0 * config.ADC_REF_VOLT), \
                patch.object(config, "ATTACH_OFF_V", 2000 / 65535.0 * config.ADC_REF_VOLT):
            for raw, attached in (
                (2001, False), (1801, False), (1800, True),
                (1801, True), (1999, True), (2000, False), (1999, False),
            ):
                ctrl.adc.read_u16 = lambda value=raw: value
                ctrl.sample_sensor()
                self.assertEqual(ctrl.attach_state, attached, raw)
                self.assertEqual(ctrl.led_attach.value(), int(attached))
                self.assertIn("attach=%d" % attached, ctrl.status_payload())
                self.assertEqual(ctrl.system_state(), "SUCTION_ATTACHED" if attached else "SUCTION_FREE")
        self.assertEqual(len(frames), 2)
        self.assertIn("state=ATTACHED", parse_frame(frames[0])[1]["payload"])
        self.assertIn("state=DETACHED", parse_frame(frames[1])[1]["payload"])

    def test_serial_indicator_lease_and_explicit_disconnect(self):
        ctrl = self.controller()
        ctrl.send_line = lambda line: None
        with patch.object(firmware.utime, "ticks_ms", return_value=100) as clock:
            ctrl.handle_command(encode_frame("1", "SET_LINK", "connected=1"))
            self.assertEqual(ctrl.led_serial.value(), 1)
            clock.return_value = 1099
            ctrl.update_serial_indicator()
            self.assertEqual(ctrl.led_serial.value(), 1)
            clock.return_value = 1100
            ctrl.update_serial_indicator()
            self.assertEqual(ctrl.led_serial.value(), 0)
            ctrl.handle_command(encode_frame("2", "SET_LINK", "connected=1"))
            ctrl.handle_command(encode_frame("3", "SET_LINK", "connected=0"))
            self.assertEqual(ctrl.led_serial.value(), 0)

    def test_invalid_link_does_not_enable_led(self):
        ctrl = self.controller()
        ctrl.send_line = lambda line: None
        ctrl.handle_command(encode_frame("1", "SET_LINK", "connected=yes"))
        self.assertEqual(ctrl.led_serial.value(), 0)

    def test_repeated_commands_do_not_rewrite_flash(self):
        ctrl = self.controller()
        ctrl.set_pump(True)
        with patch("builtins.open", side_effect=AssertionError("unexpected flash write")):
            ctrl.set_pump(True)
            self.assertTrue(ctrl._save_nv_state())

    def test_simultaneous_keys_release_wins(self):
        ctrl = self.controller()
        ctrl.send_line = lambda line: None
        ctrl.set_pump(True)
        ctrl.key_start.update = lambda: True
        ctrl.key_stop.update = lambda: True
        ctrl.poll_keys()
        self.assertFalse(ctrl.pump_on)

    def test_partial_and_oversized_serial_frames(self):
        ctrl = self.controller()
        stream = io.StringIO("@1|PING|")
        ctrl.poll.poll.side_effect = lambda _: [(0, 1)] if stream.tell() < len(stream.getvalue()) else []
        with patch.object(firmware.sys, "stdin", stream):
            self.assertEqual(ctrl._read_usb_lines(), [])
        self.assertEqual(ctrl._rx_buffer, "@1|PING|")
        stream = io.StringIO("x" * (config.USB_FRAME_MAX_CHARS + 1) + "\n" + encode_frame("2", "PING"))
        frames = []
        with patch.object(firmware.sys, "stdin", stream):
            for _ in range(5):
                frames.extend(ctrl._read_usb_lines())
        self.assertEqual(len(frames), 1)
        self.assertEqual(parse_frame(frames[0])[1]["seq"], "2")


if __name__ == "__main__":
    unittest.main()
