import threading
import time
from collections import deque
from datetime import datetime

import serial
import serial.tools.list_ports
import tkinter as tk
from tkinter import ttk, messagebox

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure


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
            result[item] = ""
            continue
        k, v = item.split("=", 1)
        result[k.strip().lower()] = v.strip()
    return result


class SerialWorker(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        while not self._stop_event.is_set():
            ser = self.app.ser
            if ser is None:
                time.sleep(0.05)
                continue

            try:
                raw = ser.readline()
                if not raw:
                    continue
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    self.app.enqueue_rx(text)
            except Exception as ex:
                self.app.enqueue_system("串口读取异常: %s" % ex)
                self.app.schedule_disconnect()
                time.sleep(0.2)


class LabGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("RP2040 真空泵科学联调台")
        self.geometry("1220x820")
        self.minsize(1080, 720)

        self.style = ttk.Style(self)
        self.configure(bg="#e8edf2")
        self._setup_style()

        self.ser = None
        self.seq = 1
        self.pending_disconnect = False

        self.rx_queue = deque()
        self.sys_queue = deque()
        self.data_lock = threading.Lock()

        self.history_t = deque(maxlen=300)
        self.history_v = deque(maxlen=300)

        self.status = {
            "pump": "0",
            "attach": "0",
            "boot_mode": "N/A",
            "cfg": "N/A",
            "v": "0.000",
            "raw": "0",
            "uptime_ms": "0",
            "fw": "N/A",
            "valve": "N/A",
            "serial_link": "0",
            "system_state": "UNKNOWN",
            "attach_on_v": "1.800",
            "attach_off_v": "2.000",
        }

        self.worker = SerialWorker(self)

        self._build_ui()
        self._refresh_ports()
        self.worker.start()

        self.after(50, self._process_queues)
        self.after(800, self._refresh_ports_timer)
        self.after(250, self._renew_link)

    def _renew_link(self):
        if self.ser is not None:
            self.send_cmd("SET_LINK", "connected=1")
        self.after(250, self._renew_link)

    def _setup_style(self):
        self.style.theme_use("clam")
        self.style.configure("Panel.TFrame", background="#f4f7fa")
        self.style.configure("Title.TLabel", background="#f4f7fa", foreground="#0b3048", font=("Segoe UI", 16, "bold"))
        self.style.configure("Hint.TLabel", background="#f4f7fa", foreground="#355a70", font=("Segoe UI", 10))
        self.style.configure("Data.TLabel", background="#f4f7fa", foreground="#1b2430", font=("Consolas", 11))
        self.style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=6)
        self.style.configure("Warn.TButton", font=("Segoe UI", 10, "bold"), padding=6, foreground="#9e1c1c")

    def _build_ui(self):
        root = ttk.Frame(self, style="Panel.TFrame", padding=10)
        root.pack(fill=tk.BOTH, expand=True)

        top = ttk.Frame(root, style="Panel.TFrame")
        top.pack(fill=tk.X)

        ttk.Label(top, text="RP2040 真空泵科学联调台", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(top, text="USB CDC + CRC16 + 实时可视化", style="Hint.TLabel").pack(side=tk.RIGHT)

        body = ttk.Frame(root, style="Panel.TFrame")
        body.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

        left = ttk.Frame(body, style="Panel.TFrame")
        left.pack(side=tk.LEFT, fill=tk.Y)

        right = ttk.Frame(body, style="Panel.TFrame")
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(12, 0))

        self._build_serial_panel(left)
        self._build_command_panel(left)
        self._build_status_panel(left)

        self._build_plot_panel(right)
        self._build_log_panel(right)

    def _build_serial_panel(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        panel.pack(fill=tk.X)

        ttk.Label(panel, text="串口连接", style="Title.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))

        ttk.Label(panel, text="端口", style="Data.TLabel").grid(row=1, column=0, sticky="w")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(panel, textvariable=self.port_var, width=16, state="readonly")
        self.port_box.grid(row=1, column=1, sticky="w", padx=(8, 8))

        ttk.Label(panel, text="波特率", style="Data.TLabel").grid(row=1, column=2, sticky="w")
        self.baud_var = tk.StringVar(value="115200")
        baud = ttk.Combobox(panel, textvariable=self.baud_var, width=10, state="readonly")
        baud["values"] = ("9600", "19200", "57600", "115200", "230400")
        baud.grid(row=1, column=3, sticky="w", padx=(8, 0))

        ttk.Button(panel, text="刷新端口", command=self._refresh_ports).grid(row=2, column=0, pady=(8, 0), sticky="w")
        ttk.Button(panel, text="连接", command=self.connect_serial).grid(row=2, column=1, pady=(8, 0), sticky="w")
        ttk.Button(panel, text="断开", style="Warn.TButton", command=self.disconnect_serial).grid(row=2, column=2, pady=(8, 0), sticky="w")

        self.conn_var = tk.StringVar(value="未连接")
        ttk.Label(panel, textvariable=self.conn_var, style="Data.TLabel").grid(row=2, column=3, padx=(8, 0), sticky="w")

    def _build_command_panel(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        panel.pack(fill=tk.X, pady=(8, 0))

        ttk.Label(panel, text="命令控制", style="Title.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))

        ttk.Button(panel, text="PING", command=lambda: self.send_cmd("PING")).grid(row=1, column=0, sticky="we", padx=(0, 6), pady=3)
        ttk.Button(panel, text="GET_STATUS", command=lambda: self.send_cmd("GET_STATUS")).grid(row=1, column=1, sticky="we", padx=(0, 6), pady=3)
        ttk.Button(panel, text="GET_CONFIG", command=lambda: self.send_cmd("GET_CONFIG")).grid(row=1, column=2, sticky="we", padx=(0, 6), pady=3)
        ttk.Button(panel, text="HELP", command=lambda: self.send_cmd("HELP")).grid(row=1, column=3, sticky="we", pady=3)

        ttk.Button(panel, text="吸取", command=lambda: self.send_cmd("PUMP_ON")).grid(row=2, column=0, columnspan=2, sticky="we", padx=(0, 6), pady=3)
        ttk.Button(panel, text="释放", command=lambda: self.send_cmd("PUMP_OFF")).grid(row=2, column=2, columnspan=2, sticky="we", pady=3)

        ttk.Label(panel, text="上电模式", style="Data.TLabel").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.boot_var = tk.StringVar(value="RESTORE")
        boot_box = ttk.Combobox(panel, textvariable=self.boot_var, width=10, state="readonly")
        boot_box["values"] = ("OFF", "ON", "RESTORE")
        boot_box.grid(row=3, column=1, sticky="w", pady=(8, 0))
        ttk.Button(panel, text="写入模式", command=self.send_set_boot_mode).grid(row=3, column=2, sticky="we", padx=(6, 6), pady=(8, 0))
        ttk.Button(panel, text="保存状态", command=lambda: self.send_cmd("SAVE_STATE")).grid(row=3, column=3, sticky="we", pady=(8, 0))

        ttk.Label(panel, text="自定义负载", style="Data.TLabel").grid(row=4, column=0, sticky="w", pady=(8, 0))
        self.custom_cmd_var = tk.StringVar(value="GET_STATUS")
        self.custom_payload_var = tk.StringVar(value="")
        ttk.Entry(panel, textvariable=self.custom_cmd_var, width=16).grid(row=4, column=1, sticky="we", pady=(8, 0), padx=(0, 6))
        ttk.Entry(panel, textvariable=self.custom_payload_var, width=24).grid(row=4, column=2, sticky="we", pady=(8, 0), padx=(0, 6))
        ttk.Button(panel, text="发送", command=self.send_custom).grid(row=4, column=3, sticky="we", pady=(8, 0))

    def _build_status_panel(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        panel.pack(fill=tk.X, pady=(8, 0))

        ttk.Label(panel, text="设备状态", style="Title.TLabel").pack(anchor="w", pady=(0, 8))

        self.status_text = tk.StringVar(value="等待数据...")
        ttk.Label(panel, textvariable=self.status_text, style="Data.TLabel", justify=tk.LEFT).pack(anchor="w")

        lamp_wrap = ttk.Frame(panel, style="Panel.TFrame")
        lamp_wrap.pack(fill=tk.X, pady=(8, 0))

        self.canvas_lamp = tk.Canvas(lamp_wrap, width=370, height=82, bg="#f4f7fa", highlightthickness=0)
        self.canvas_lamp.pack(anchor="w")

        self.lamp_pump = self._draw_lamp(12, 20, "LED1")
        self.lamp_release = self._draw_lamp(102, 20, "LED2")
        self.lamp_attach = self._draw_lamp(192, 20, "LED3")
        self.lamp_link = self._draw_lamp(282, 20, "Link")

    def _draw_lamp(self, x, y, label):
        lamp = self.canvas_lamp.create_oval(x, y, x + 28, y + 28, fill="#b4bcc6", outline="#6d7785")
        self.canvas_lamp.create_text(x + 14, y + 44, text=label, fill="#1e2a39", font=("Segoe UI", 9, "bold"))
        return lamp

    def _set_lamp(self, lamp_id, on, color_on):
        fill = color_on if on else "#b4bcc6"
        self.canvas_lamp.itemconfig(lamp_id, fill=fill)

    def _build_plot_panel(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        panel.pack(fill=tk.BOTH, expand=True)

        ttk.Label(panel, text="压力电压实时曲线", style="Title.TLabel").pack(anchor="w", pady=(0, 8))

        fig = Figure(figsize=(7.5, 4.0), dpi=100)
        self.ax = fig.add_subplot(111)
        self.ax.set_facecolor("#eef5fb")
        self.ax.grid(True, linestyle="--", alpha=0.35)
        self.ax.set_ylabel("Voltage (V)")
        self.ax.set_xlabel("Time (s)")
        self.line_v, = self.ax.plot([], [], color="#0b84f3", linewidth=2.1, label="Sensor V")
        self.attach_line = self.ax.axhline(1.8, color="#1f9d55", linestyle=":", linewidth=1.5, label="Attach <= 1.8V")
        self.detach_line = self.ax.axhline(2.0, color="#d94841", linestyle=":", linewidth=1.5, label="Detach >= 2.0V")
        self.ax.legend(loc="upper right", framealpha=0.85)

        self.canvas_fig = FigureCanvasTkAgg(fig, master=panel)
        self.canvas_fig.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def _build_log_panel(self, parent):
        panel = ttk.Frame(parent, style="Panel.TFrame", padding=8)
        panel.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        ttk.Label(panel, text="通信日志", style="Title.TLabel").pack(anchor="w", pady=(0, 8))

        self.log = tk.Text(panel, height=12, bg="#0d1b2a", fg="#dbe9f6", insertbackground="#dbe9f6", wrap=tk.NONE)
        self.log.pack(fill=tk.BOTH, expand=True)

        self.log.tag_config("tx", foreground="#ffd166")
        self.log.tag_config("rx", foreground="#7bdff2")
        self.log.tag_config("evt", foreground="#8ecae6")
        self.log.tag_config("rsp", foreground="#a8dadc")
        self.log.tag_config("err", foreground="#ff6b6b")
        self.log.tag_config("sys", foreground="#cdb4db")

    def _refresh_ports_timer(self):
        if self.ser is None:
            self._refresh_ports()
        self.after(2000, self._refresh_ports_timer)

    def _refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_box["values"] = ports
        if ports and (self.port_var.get() not in ports):
            self.port_var.set(ports[0])

    def connect_serial(self):
        if self.ser is not None:
            return

        port = self.port_var.get().strip()
        if not port:
            messagebox.showwarning("提示", "请先选择串口")
            return

        try:
            self.ser = serial.Serial(port=port, baudrate=int(self.baud_var.get()), timeout=0.1, write_timeout=0.5)
            self.history_t.clear()
            self.history_v.clear()
            with self.data_lock:
                self.rx_queue.clear()
            self.status.update(pump="N/A", attach="N/A", valve="N/A", serial_link="0")
            self.status_text.set("等待设备状态...")
            self.send_cmd("SET_LINK", "connected=1")
            self.send_cmd("GET_STATUS")
            self.conn_var.set("已连接: %s" % port)
            self._set_lamp(self.lamp_link, True, "#2a9d8f")
            self.append_log("SYS", "串口已连接 %s" % port)
        except Exception as ex:
            messagebox.showerror("连接失败", str(ex))

    def disconnect_serial(self):
        if self.ser is None:
            return
        self.send_cmd("SET_LINK", "connected=0")
        try:
            self.ser.close()
        except Exception:
            pass
        self.ser = None
        self.conn_var.set("未连接")
        self.status_text.set("未连接，设备状态未知")
        for lamp in (self.lamp_pump, self.lamp_release, self.lamp_attach):
            self._set_lamp(lamp, False, "#2a9d8f")
        self._set_lamp(self.lamp_link, False, "#2a9d8f")
        self.append_log("SYS", "串口已断开")

    def schedule_disconnect(self):
        self.pending_disconnect = True

    def enqueue_rx(self, text):
        with self.data_lock:
            self.rx_queue.append(text)

    def enqueue_system(self, text):
        with self.data_lock:
            self.sys_queue.append(text)

    def send_cmd(self, cmd, payload=""):
        if self.ser is None:
            self.append_log("ERR", "未连接串口")
            return

        seq = str(self.seq)
        self.seq += 1

        frame = encode_frame(seq, cmd.upper(), payload)
        try:
            data = frame.encode("utf-8")
            if self.ser.write(data) != len(data):
                raise IOError("incomplete serial write")
            self.append_log("TX", frame.strip())
        except Exception as ex:
            self.append_log("ERR", "发送失败: %s" % ex)

    def send_set_boot_mode(self):
        mode = self.boot_var.get().strip().upper()
        self.send_cmd("SET_BOOT_MODE", "mode=%s" % mode)

    def send_custom(self):
        cmd = self.custom_cmd_var.get().strip().upper()
        payload = self.custom_payload_var.get().strip()
        if not cmd:
            self.append_log("ERR", "自定义命令为空")
            return
        self.send_cmd(cmd, payload)

    def append_log(self, kind, text):
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        line = "[%s] [%s] %s\n" % (ts, kind, text)
        tag = "sys"
        if kind == "TX":
            tag = "tx"
        elif kind == "RX":
            tag = "rx"
        elif kind == "EVT":
            tag = "evt"
        elif kind == "RSP":
            tag = "rsp"
        elif kind == "ERR":
            tag = "err"

        self.log.insert(tk.END, line, tag)
        self.log.see(tk.END)

    def _apply_payload_to_status(self, kv):
        for k in ("pump", "attach", "boot_mode", "cfg", "v", "raw", "uptime_ms", "fw", "valve", "serial_link", "system_state", "attach_on_v", "attach_off_v"):
            if k in kv:
                self.status[k] = kv[k]

        try:
            v = float(self.status.get("v", "0") or "0")
        except ValueError:
            v = 0.0

        t = time.time()
        if "v" in kv:
            self.history_t.append(t)
            self.history_v.append(v)

        pump = self.status["pump"]
        state = "等待状态" if pump not in ("0", "1") else "释放" if pump == "0" else "吸取-吸到物品" if self.status["attach"] == "1" else "吸取-未吸到物品"
        lines = [
            "STATE     : %s" % state,
            "GP4       : %s (1=energized)" % self.status["valve"],
            "GP25      : %s" % self.status["serial_link"],
            "FW        : %s" % self.status["fw"],
            "CFG       : %s" % self.status["cfg"],
            "BOOT_MODE : %s" % self.status["boot_mode"],
            "PUMP      : %s" % ("ON" if self.status["pump"] == "1" else "OFF"),
            "ATTACH    : %s" % ("YES" if self.status["attach"] == "1" else "NO"),
            "Voltage   : %s V" % self.status["v"],
            "ADC Raw   : %s" % self.status["raw"],
            "Uptime    : %s ms" % self.status["uptime_ms"],
        ]
        self.status_text.set("\n".join(lines))

        self._set_lamp(self.lamp_pump, self.status["pump"] == "1", "#f4a261")
        self._set_lamp(self.lamp_release, self.status["pump"] == "0", "#0b84f3")
        self._set_lamp(self.lamp_attach, self.status["attach"] == "1", "#2a9d8f")

    def _update_plot(self):
        if not self.history_t:
            return

        t0 = self.history_t[0]
        xs = [t - t0 for t in self.history_t]
        ys = list(self.history_v)
        self.line_v.set_data(xs, ys)
        self.attach_line.set_ydata([float(self.status["attach_on_v"])] * 2)
        self.detach_line.set_ydata([float(self.status["attach_off_v"])] * 2)
        self.attach_line.set_label("Attach <= %sV" % self.status["attach_on_v"])
        self.detach_line.set_label("Detach >= %sV" % self.status["attach_off_v"])
        self.ax.legend(loc="upper right")

        xmin = max(0.0, xs[-1] - 30.0)
        xmax = max(30.0, xs[-1] + 1.0)
        self.ax.set_xlim(xmin, xmax)

        y_min = min(min(ys), 1.6) - 0.1
        y_max = max(max(ys), 2.2) + 0.1
        if y_max - y_min < 0.5:
            y_max = y_min + 0.5
        self.ax.set_ylim(y_min, y_max)

        self.canvas_fig.draw_idle()

    def _process_queues(self):
        if self.pending_disconnect:
            self.pending_disconnect = False
            self.disconnect_serial()

        with self.data_lock:
            rx_items = list(self.rx_queue)
            self.rx_queue.clear()
            sys_items = list(self.sys_queue)
            self.sys_queue.clear()

        for msg in sys_items:
            self.append_log("SYS", msg)

        for line in rx_items:
            self.append_log("RX", line)
            ok, parsed = parse_frame(line)
            if not ok:
                self.append_log("ERR", "帧校验失败: %s" % parsed)
                continue

            cmd = parsed["cmd"]
            kv = parse_kv(parsed["payload"])

            if cmd == "RSP":
                self.append_log("RSP", parsed["payload"])
                self._apply_payload_to_status(kv)
            elif cmd == "EVT":
                self.append_log("EVT", parsed["payload"])
                self._apply_payload_to_status(kv)
            else:
                self.append_log("SYS", "未知上行 CMD: %s" % cmd)

        self._update_plot()
        self.after(60, self._process_queues)

    def on_close(self):
        self.worker.stop()
        self.disconnect_serial()
        self.destroy()


if __name__ == "__main__":
    app = LabGUI()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
