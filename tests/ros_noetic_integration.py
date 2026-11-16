"""Run with Noetic sourced: real ROS service/topics over a simulated USB PTY."""

import contextlib
import io
import json
import os
import pathlib
import pty
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tty
import xmlrpc.client

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "firmware"))
import config
import main as firmware
from lib.protocol import parse_frame, encode_frame


def wait_for(predicate, message, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(message)


def run():
    with tempfile.TemporaryDirectory() as temp:
        config.NV_STATE_FILE = os.path.join(temp, "nv_state.json")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        os.environ["ROS_MASTER_URI"] = "http://127.0.0.1:%d" % port
        os.environ["ROS_HOSTNAME"] = "127.0.0.1"
        os.environ["ROS_LOG_DIR"] = os.path.join(temp, "ros_logs")
        master = subprocess.Popen(["roscore", "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        node = None
        master_fd, slave_fd = pty.openpty()
        tty.setraw(slave_fd)
        stop = threading.Event()
        controls = {"voltage": 3.1, "reply": "OK"}
        with contextlib.redirect_stdout(io.StringIO()):
            controller = firmware.VacuumController()
        controller.send_line = lambda line: os.write(master_fd, line.encode())

        def simulate():
            buffer = b""
            while not stop.is_set():
                controller.adc.read_u16 = lambda: int(controls["voltage"] / 3.3 * 65535)
                controller.sample_sensor()
                controller.update_serial_indicator()
                if select.select([master_fd], [], [], 0.02)[0]:
                    buffer += os.read(master_fd, 4096)
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        ok, frame = parse_frame(line.decode())
                        if ok and frame["cmd"].startswith("PUMP_") and controls["reply"] != "OK":
                            if controls["reply"] == "ERR":
                                controller.send_line(encode_frame(frame["seq"], "RSP", "code=ERR;reason=TEST"))
                        else:
                            controller.handle_command(line.decode())

        thread = threading.Thread(target=simulate, daemon=True)
        thread.start()
        try:
            def master_ready():
                try:
                    return xmlrpc.client.ServerProxy(os.environ["ROS_MASTER_URI"]).getPid("test")[0] == 1
                except OSError:
                    return False
            wait_for(master_ready, "isolated ROS master did not start")
            import rospy
            from std_msgs.msg import String, Bool
            from std_srvs.srv import SetBool
            rospy.init_node("airgrip_integration_test", anonymous=True, disable_signals=True)
            received = {}
            rospy.Subscriber("/airgrip_host/status", String, lambda msg: received.update(json.loads(msg.data)))
            command = rospy.Publisher("/airgrip_host/pump_cmd", Bool, queue_size=1)
            log_path = ROOT / "verification" / "ros_node.log"
            log_path.parent.mkdir(exist_ok=True)
            with log_path.open("w") as log:
                node = subprocess.Popen([
                    sys.executable, str(ROOT / "host/python/host_ros.py"),
                    "_port:=" + os.ttyname(slave_fd), "_serial_timeout:=0.05", "_ack_timeout:=0.3",
                ], stdout=log, stderr=subprocess.STDOUT)
                rospy.wait_for_service("/airgrip_host/set_pump", timeout=8)
                service = rospy.ServiceProxy("/airgrip_host/set_pump", SetBool)
                wait_for(lambda: received.get("serial_link"), "serial link lease missing")
                assert service(True).success
                wait_for(lambda: received.get("system_state") == "SUCTION_FREE", "suction/free state missing")
                assert controller.pump.value() == 1 and controller.valve.value() == 0
                controls["voltage"] = 1.35
                wait_for(lambda: received.get("system_state") == "SUCTION_ATTACHED", "attach state missing")
                assert service(False).success
                wait_for(lambda: received.get("system_state") == "RELEASE", "release state missing")
                assert controller.pump.value() == 0 and controller.valve.value() == 1
                assert received["attach"] is True  # LED3 is independent of release.
                for reply in ("ERR", "TIMEOUT"):
                    controls["reply"] = reply
                    assert not service(True).success, "service accepted " + reply
                controls["reply"] = "OK"
                wait_for(lambda: command.get_num_connections() > 0, "command subscriber missing")
                command.publish(Bool(data=True))
                wait_for(lambda: controller.pump_on, "legacy topic did not start suction")
                node.kill()
                node.wait(timeout=5)
                wait_for(lambda: controller.led_serial.value() == 0, "lease did not expire", timeout=1.3)
                assert controller.pump_on  # Link loss affects indicator only.
                print("PASS: Noetic service ACK/ERR/timeout, legacy topic, three states, valve polarity, independent attach and 1s lease")
        finally:
            stop.set()
            thread.join(timeout=2)
            if node is not None and node.poll() is None:
                node.terminate()
                node.wait(timeout=5)
            master.terminate()
            master.wait(timeout=10)
            os.close(master_fd)
            os.close(slave_fd)


if __name__ == "__main__":
    run()
