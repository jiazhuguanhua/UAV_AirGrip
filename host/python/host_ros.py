#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""ROS1 Noetic USB CDC bridge; legacy pump commands control suction/release."""
import json
import threading
import time

import rospy
import serial
from std_msgs.msg import Bool, Float32, String
from std_srvs.srv import SetBool, SetBoolResponse


def crc16_modbus(data_bytes):
    crc = 0xFFFF
    for b in data_bytes:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def crc_text(body):
    return "%04X" % crc16_modbus(body.encode("utf-8"))


def encode_frame(seq, cmd, payload=""):
    body = "%s|%s|%s" % (seq, cmd, payload)
    return "@%s|%s\n" % (body, crc_text(body))


def parse_frame(line):
    text = line.strip()
    if not text or not text.startswith("@"):
        return False, "BAD_PREFIX"

    parts = text[1:].split("|")
    if len(parts) != 4:
        return False, "BAD_FIELDS"

    seq, cmd, payload, crc = parts
    body = "%s|%s|%s" % (seq, cmd, payload)
    if crc.upper() != crc_text(body):
        return False, "BAD_CRC"

    return True, {"seq": seq, "cmd": cmd.upper(), "payload": payload}


def parse_kv(payload):
    result = {}
    if not payload:
        return result

    for item in payload.split(";"):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            result[item.lower()] = ""
            continue
        k, v = item.split("=", 1)
        result[k.strip().lower()] = v.strip()
    return result


class AirGripHostNode(object):
    def __init__(self):
        rospy.init_node("airgrip_host", anonymous=False)

        self.port = rospy.get_param("~port", "/dev/ttyACM0")
        self.baud = int(rospy.get_param("~baud", 115200))
        self.serial_timeout = float(rospy.get_param("~serial_timeout", 0.2))
        self.reconnect_interval = float(rospy.get_param("~reconnect_interval", 1.0))
        self.status_poll_interval = float(rospy.get_param("~status_poll_interval", 0.5))
        self.ack_timeout = float(rospy.get_param("~ack_timeout", 0.8))

        self.seq = 1
        self.ser = None
        self.ser_lock = threading.Lock()
        self.pending = {}
        self.stop_event = threading.Event()

        self.status = {
            "pump": False,
            "valve": False,
            "serial_link": False,
            "system_state": "UNKNOWN",
            "attach": False,
            "link": False,
            "voltage": 0.0,
            "raw": "0",
            "boot_mode": "N/A",
            "cfg": "N/A",
            "uptime_ms": "0",
            "fw": "N/A",
            "last_rx": "",
            "last_update": 0.0,
        }

        self.status_pub = rospy.Publisher("~status", String, queue_size=10, latch=True)
        self.attach_pub = rospy.Publisher("~attach", Bool, queue_size=10, latch=True)
        self.link_pub = rospy.Publisher("~link", Bool, queue_size=10, latch=True)
        self.voltage_pub = rospy.Publisher("~voltage", Float32, queue_size=10)
        self.pump_pub = rospy.Publisher("~pump", Bool, queue_size=10, latch=True)
        # valve means coil energized / GP4 high, not pneumatic open/closed.
        self.valve_pub = rospy.Publisher("~valve", Bool, queue_size=10, latch=True)
        self.state_pub = rospy.Publisher("~system_state", String, queue_size=10, latch=True)

        self.set_pump_srv = rospy.Service("~set_pump", SetBool, self.handle_set_pump)
        self.pump_cmd_sub = rospy.Subscriber("~pump_cmd", Bool, self.on_pump_cmd, queue_size=10)

        self.reader_thread = threading.Thread(target=self.reader_loop, daemon=True)
        self.reader_thread.start()

        self.last_connect_try = 0.0
        self.last_status_poll = 0.0
        self.last_link_refresh = 0.0
        self.publish_status()

        rospy.on_shutdown(self.on_shutdown)

    def on_shutdown(self):
        self.send_cmd("SET_LINK", "connected=0")
        self.stop_event.set()
        self.disconnect_serial()

    def connect_serial(self):
        with self.ser_lock:
            if self.ser is not None:
                return True

            try:
                self.ser = serial.Serial(
                    port=self.port,
                    baudrate=self.baud,
                    timeout=self.serial_timeout,
                    write_timeout=0.5,
                )
                self.status["link"] = True
                self.status["last_update"] = time.time()
                rospy.loginfo("Serial connected: %s @ %d", self.port, self.baud)
            except Exception as ex:
                self.ser = None
                self.status["link"] = False
                rospy.logwarn_throttle(5.0, "Serial connect failed (%s): %s", self.port, ex)
                self.publish_status()
                return False

        self.publish_status()
        self.send_cmd("SET_LINK", "connected=1")
        self.send_cmd("PING")
        return True

    def disconnect_serial(self, expected=None):
        with self.ser_lock:
            if expected is not None and self.ser is not expected:
                return
            ser = self.ser
            self.ser = None
            for event, result in self.pending.values():
                result["code"] = "DISCONNECTED"
                event.set()

        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

        self.status["link"] = False
        self.status["serial_link"] = False
        self.publish_status()

    def send_cmd(self, cmd, payload="", wait_ack=False):
        event = threading.Event()
        result = {}
        with self.ser_lock:
            ser = self.ser
            if ser is None:
                return False

            seq = str(self.seq)
            self.seq += 1
            frame = encode_frame(seq, cmd.upper(), payload)
            if wait_ack:
                self.pending[seq] = (event, result)
            try:
                data = frame.encode("utf-8")
                if ser.write(data) != len(data):
                    raise IOError("incomplete serial write")
                rospy.logdebug("TX: %s", frame.strip())
            except Exception as ex:
                self.pending.pop(seq, None)
                rospy.logwarn("Serial write failed: %s", ex)
                failed = True
            else:
                failed = False
        if failed:
            self.disconnect_serial(expected=ser)
            return False
        if not wait_ack:
            return True
        event.wait(self.ack_timeout)
        with self.ser_lock:
            self.pending.pop(seq, None)
        return result.get("code") == "OK"

    def handle_set_pump(self, req):
        cmd = "PUMP_ON" if req.data else "PUMP_OFF"
        ok = self.send_cmd(cmd, wait_ack=True)
        if ok:
            return SetBoolResponse(success=True, message="device acknowledged %s" % cmd)
        return SetBoolResponse(success=False, message="device error, disconnected or ACK timeout")

    def on_pump_cmd(self, msg):
        cmd = "PUMP_ON" if msg.data else "PUMP_OFF"
        self.send_cmd(cmd)

    def reader_loop(self):
        while not self.stop_event.is_set() and not rospy.is_shutdown():
            with self.ser_lock:
                ser = self.ser

            if ser is None:
                time.sleep(0.05)
                continue

            try:
                raw = ser.readline()
                if not raw:
                    continue
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    self.handle_rx_line(text)
            except Exception as ex:
                rospy.logwarn("Serial read failed: %s", ex)
                self.disconnect_serial(expected=ser)
                time.sleep(0.2)

    def handle_rx_line(self, line):
        rospy.logdebug("RX: %s", line)
        ok, parsed = parse_frame(line)
        if not ok:
            rospy.logwarn("Frame parse error: %s, line=%s", parsed, line)
            return

        cmd = parsed["cmd"]
        kv = parse_kv(parsed["payload"])

        if cmd in ("RSP", "EVT"):
            self.apply_status_kv(kv)
            if cmd == "RSP":
                with self.ser_lock:
                    pending = self.pending.get(parsed["seq"])
                    if pending is not None:
                        pending[1].update(kv)
                        pending[0].set()
        else:
            rospy.logdebug("Unknown uplink cmd=%s payload=%s", cmd, parsed["payload"])

    def apply_status_kv(self, kv):
        if "pump" in kv:
            self.status["pump"] = (kv["pump"] == "1")
        if "attach" in kv:
            self.status["attach"] = (kv["attach"] == "1")
        for key in ("valve", "serial_link"):
            if key in kv:
                self.status[key] = kv[key] == "1"
        if "system_state" in kv:
            self.status["system_state"] = kv["system_state"]
        elif "pump" in kv or "attach" in kv:
            self.status["system_state"] = (
                "SUCTION_ATTACHED" if self.status["attach"] else "SUCTION_FREE"
            ) if self.status["pump"] else "RELEASE"
        if "v" in kv:
            try:
                self.status["voltage"] = float(kv["v"])
            except ValueError:
                pass

        for k in ("raw", "boot_mode", "cfg", "uptime_ms", "fw"):
            if k in kv:
                self.status[k] = kv[k]

        self.status["last_rx"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.status["last_update"] = time.time()
        self.publish_status()

    def publish_status(self):
        status_out = {
            "attach": bool(self.status["attach"]),
            "link": bool(self.status["link"]),
            "voltage": float(self.status["voltage"]),
            "pump": bool(self.status["pump"]),
            "valve": bool(self.status["valve"]),
            "serial_link": bool(self.status["serial_link"]),
            "system_state": self.status["system_state"],
            "raw": self.status["raw"],
            "boot_mode": self.status["boot_mode"],
            "cfg": self.status["cfg"],
            "uptime_ms": self.status["uptime_ms"],
            "fw": self.status["fw"],
            "last_rx": self.status["last_rx"],
            "stamp": rospy.Time.now().to_sec(),
        }

        self.status_pub.publish(String(data=json.dumps(status_out, ensure_ascii=True)))
        self.attach_pub.publish(Bool(data=bool(self.status["attach"])))
        self.link_pub.publish(Bool(data=bool(self.status["link"])))
        self.voltage_pub.publish(Float32(data=float(self.status["voltage"])))
        self.pump_pub.publish(Bool(data=bool(self.status["pump"])))
        self.valve_pub.publish(Bool(data=bool(self.status["valve"])))
        self.state_pub.publish(String(data=self.status["system_state"]))

    def spin(self):
        rate = rospy.Rate(20)
        while not rospy.is_shutdown():
            now = time.monotonic()

            if self.ser is None and (now - self.last_connect_try) >= self.reconnect_interval:
                self.last_connect_try = now
                self.connect_serial()

            if self.ser is not None and (now - self.last_status_poll) >= self.status_poll_interval:
                self.last_status_poll = now
                self.send_cmd("GET_STATUS")

            if self.ser is not None and (now - self.last_link_refresh) >= 0.25:
                self.last_link_refresh = now
                self.send_cmd("SET_LINK", "connected=1")

            rate.sleep()


def main():
    node = AirGripHostNode()
    node.spin()


if __name__ == "__main__":
    main()
