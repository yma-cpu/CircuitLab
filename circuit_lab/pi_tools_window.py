"""Compact, on-demand controls for Raspberry Pi GPIO and system information."""

import tkinter as tk
from tkinter import ttk

from circuit_lab.pi_tools import GPIO_PINS
from circuit_lab.theme import THEMES

PHYSICAL_PINS = {4: 7, 5: 29, 6: 31, 12: 32, 13: 33, 16: 36, 17: 11,
                 18: 12, 19: 35, 20: 38, 21: 40, 22: 15, 23: 16,
                 24: 18, 25: 22, 26: 37, 27: 13}


class PiToolsWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Raspberry Pi - GPIO / システム情報")
        self.geometry(f"{min(550, self.winfo_screenwidth() - 60)}x{min(430, self.winfo_screenheight() - 100)}")
        self.minsize(420, 310)
        self.protocol("WM_DELETE_WINDOW", app.close_pi_tools)
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True, padx=6, pady=6)
        gpio = ttk.Frame(tabs, padding=10)
        info = ttk.Frame(tabs, padding=10)
        tabs.add(gpio, text="GPIO")
        tabs.add(info, text="システム情報")

        ttk.Label(gpio, text="GPIOは3.3Vです。5Vを入力しないでください。", wraplength=490).pack(anchor="w")
        ttk.Label(gpio, text="LEDには電流制限抵抗を使用してください。番号はBCM方式です。", wraplength=490).pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(gpio)
        row.pack(fill="x")
        ttk.Label(row, text="GPIO番号").pack(side="left")
        self.pin = ttk.Combobox(row, values=GPIO_PINS, width=6, state="readonly")
        self.pin.set("17")
        self.pin.pack(side="left", padx=8)
        self.pin_position = ttk.Label(row, text="物理ピン11番")
        self.pin_position.pack(side="left")
        self.pin.bind("<<ComboboxSelected>>", lambda _event: self.pin_position.configure(
            text=f"物理ピン{PHYSICAL_PINS[int(self.pin.get())]}番",
        ))
        ttk.Label(gpio, text="出力: 抵抗付きLEDをGPIOとGNDの間に接続").pack(anchor="w", pady=(12, 3))
        output_row = ttk.Frame(gpio)
        output_row.pack(fill="x")
        self.on_button = ttk.Button(output_row, text="出力 ON", command=lambda: app.start_pi_tool("on", int(self.pin.get())))
        self.on_button.pack(side="left")
        self.off_button = ttk.Button(output_row, text="出力 OFF", command=app.stop_pi_tool)
        self.off_button.pack(side="left", padx=6)
        ttk.Label(gpio, text="入力: ボタンをGPIOとGNDの間に接続（内部プルアップ）", wraplength=490).pack(anchor="w", pady=(14, 3))
        self.read_button = ttk.Button(gpio, text="入力を1回読む", command=lambda: app.start_pi_tool("read", int(self.pin.get())))
        self.read_button.pack(anchor="w")
        self.gpio_status = ttk.Label(gpio, text="待機中", wraplength=490)
        self.gpio_status.pack(fill="x", pady=(12, 0))

        self.info_button = ttk.Button(info, text="今の情報を取得", command=lambda: app.start_pi_tool("system"))
        self.info_button.pack(anchor="w")
        ttk.Label(info, text="操作した時だけ取得します。自動更新は行いません。", wraplength=490).pack(anchor="w", pady=(8, 8))
        self.info_text = ttk.Label(info, text="未取得", justify="left", wraplength=490)
        self.info_text.pack(anchor="w", fill="x")
        self.set_theme(app.settings["theme"])
        self.update_controls()

    def set_theme(self, name):
        self.configure(background=THEMES[name]["background"])

    def update_controls(self):
        busy = self.app.pi_tool_runner.busy
        operation = self.app.pi_tool_operation
        ready = self.app.pi_enabled and self.app.active_run_id is None
        self.pin.configure(state="disabled" if busy else "readonly")
        self.on_button.configure(state="normal" if ready and not busy else "disabled")
        self.read_button.configure(state="normal" if ready and not busy else "disabled")
        self.info_button.configure(state="normal" if ready and not busy else "disabled")
        self.off_button.configure(state="normal" if busy and operation == "on" else "disabled")


def format_system_info(info):
    def size(value, divisor, unit):
        return "取得できません" if value is None else f"{value / divisor:,.1f} {unit}"
    uptime = info.get("uptime_s")
    return "\n".join((
        f"ホスト名: {info['hostname']}",
        f"OS: {info['os']}",
        f"CPU: {info['arch']}",
        f"Python: {info['python']}",
        f"CPU負荷（1分平均）: {'取得できません' if info.get('load_1') is None else info['load_1']}",
        f"稼働時間: {'取得できません' if uptime is None else f'{uptime // 3600}時間{uptime % 3600 // 60}分'}",
        f"メモリ空き / 全体: {size(info.get('memory_available_kib'), 1024, 'MiB')} / "
        f"{size(info.get('memory_total_kib'), 1024, 'MiB')}",
        f"ディスク空き / 全体: {size(info.get('disk_free_bytes'), 1024 ** 3, 'GiB')} / "
        f"{size(info.get('disk_total_bytes'), 1024 ** 3, 'GiB')}",
        f"CPU温度: {'取得できません' if info.get('temperature_c') is None else str(info['temperature_c']) + ' °C'}",
    ))
