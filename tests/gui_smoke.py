"""Tk GUI smoke test with a fake serial port; requires host/requirements.txt."""

import importlib.util
import pathlib
import time
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("host_gui", ROOT / "host/python/host_gui.py")
gui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gui)


class FakeSerial:
    def __init__(self, **kwargs):
        self.frames = []

    def write(self, data):
        self.frames.append(gui.parse_frame(data.decode())[1])
        return len(data)

    def readline(self):
        time.sleep(0.01)
        return b""

    def close(self):
        pass


with patch.object(gui.serial.tools.list_ports, "comports", return_value=[]), patch.object(gui.serial, "Serial", FakeSerial):
    app = gui.LabGUI()
    app.withdraw()
    try:
        app.port_var.set("FAKE")
        app.connect_serial()
        serial = app.ser
        assert serial.frames[0]["cmd"] == "SET_LINK"
        assert serial.frames[1]["cmd"] == "GET_STATUS"
        for pump, attach, valve, state in (
            ("1", "0", "0", "吸取-未吸到物品"),
            ("1", "1", "0", "吸取-吸到物品"),
            ("0", "1", "1", "释放"),
        ):
            app._apply_payload_to_status({"pump": pump, "attach": attach, "valve": valve})
            app.update_idletasks()
            assert state in app.status_text.get()
            assert (app.canvas_lamp.itemcget(app.lamp_attach, "fill") == "#2a9d8f") == (attach == "1")
        app._renew_link()
        assert serial.frames[-1]["payload"] == "connected=1"
        app.disconnect_serial()
        assert serial.frames[-1]["payload"] == "connected=0"
        assert "未连接" in app.status_text.get()
        print("PASS: Tk GUI states, independent LED3, connection lease and disconnect")
    finally:
        app.on_close()
        app.worker.join(timeout=1)
