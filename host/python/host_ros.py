#!/usr/bin/env python3
# -*- coding: utf-8 -*-

'''
实现结果对应你的 3 点需求：

控制泵开关
提供服务：~set_pump（std_srvs/SetBool），true 对应 PUMP_ON，false 对应 PUMP_OFF。
提供订阅：~pump_cmd（std_msgs/Bool），可直接发布布尔值控制泵。
暴露 status（attach、Link、adc 电压）
发布综合状态：~status（std_msgs/String，JSON 格式，包含 attach、link、voltage 等字段）。
同时发布独立字段：
~attach（std_msgs/Bool）
~link（std_msgs/Bool）
~voltage（std_msgs/Float32）
启动后自动持续连接 ACM0，并连接后先发 ping 使能
默认端口为 /dev/ttyACM0，断开后持续重试重连。
连接成功后立即发送 PING。
另外周期发送 GET_STATUS，持续刷新状态数据。
补充说明：

串口协议、CRC16、帧编解码逻辑与 GUI 版本保持一致。
已做静态错误检查，新文件无语法/导入错误。
运行依赖：rospy、pyserial、std_msgs、std_srvs（Noetic 环境默认有 rospy/std 消息，pyserial 需确保已安装）。
'''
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

        self.seq = 1
        self.ser = None
        self.ser_lock = threading.Lock()
        self.stop_event = threading.Event()

        self.status = {
            "pump": False,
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

        self.set_pump_srv = rospy.Service("~set_pump", SetBool, self.handle_set_pump)
        self.pump_cmd_sub = rospy.Subscriber("~pump_cmd", Bool, self.on_pump_cmd, queue_size=10)

        self.reader_thread = threading.Thread(target=self.reader_loop, daemon=True)
        self.reader_thread.start()

        self.last_connect_try = 0.0
        self.last_status_poll = 0.0
        self.publish_status()

        rospy.on_shutdown(self.on_shutdown)

    def on_shutdown(self):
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
        self.send_cmd("PING")
        return True

    def disconnect_serial(self):
        with self.ser_lock:
            ser = self.ser
            self.ser = None

        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

        self.status["link"] = False
        self.publish_status()

    def send_cmd(self, cmd, payload=""):
        with self.ser_lock:
            ser = self.ser
            if ser is None:
                return False

            seq = str(self.seq)
            self.seq += 1
            frame = encode_frame(seq, cmd.upper(), payload)
            try:
                ser.write(frame.encode("utf-8"))
                rospy.logdebug("TX: %s", frame.strip())
                return True
            except Exception as ex:
                rospy.logwarn("Serial write failed: %s", ex)

        self.disconnect_serial()
        return False

    def handle_set_pump(self, req):
        cmd = "PUMP_ON" if req.data else "PUMP_OFF"
        ok = self.send_cmd(cmd)
        if ok:
            return SetBoolResponse(success=True, message="sent %s" % cmd)
        return SetBoolResponse(success=False, message="serial not connected")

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
                self.disconnect_serial()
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
        else:
            rospy.logdebug("Unknown uplink cmd=%s payload=%s", cmd, parsed["payload"])

    def apply_status_kv(self, kv):
        if "pump" in kv:
            self.status["pump"] = (kv["pump"] == "1")
        if "attach" in kv:
            self.status["attach"] = (kv["attach"] == "1")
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

    def spin(self):
        rate = rospy.Rate(20)
        while not rospy.is_shutdown():
            now = time.time()

            if self.ser is None and (now - self.last_connect_try) >= self.reconnect_interval:
                self.last_connect_try = now
                self.connect_serial()

            if self.ser is not None and (now - self.last_status_poll) >= self.status_poll_interval:
                self.last_status_poll = now
                self.send_cmd("GET_STATUS")

            rate.sleep()


def main():
    node = AirGripHostNode()
    node.spin()


if __name__ == "__main__":
    main()
