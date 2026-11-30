"""On-demand Raspberry Pi GPIO and system information over strict OpenSSH."""

import json
import os
import queue
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading

from circuit_lab.ssh_probe import classify_ssh_error, ssh_base_arguments


# Avoid pins reserved for HAT IDs and common I2C/SPI/UART functions in this first GPIO UI.
GPIO_PINS = (4, 5, 6, 12, 13, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27)

_INFO_SCRIPT = '''import json, os, platform, shutil, socket
def read(path):
    try:
        return open(path, encoding="ascii").read().strip()
    except (OSError, ValueError):
        return None
try:
    os_name = platform.freedesktop_os_release().get("PRETTY_NAME", platform.system())
except (AttributeError, OSError):
    os_name = platform.system()
memory = {}
for line in (read("/proc/meminfo") or "").splitlines():
    key, _, value = line.partition(":")
    if key in ("MemTotal", "MemAvailable"):
        memory[key] = int(value.strip().split()[0])
disk = shutil.disk_usage("/")
try:
    load_1 = round(os.getloadavg()[0], 2)
except OSError:
    load_1 = None
raw_temp = read("/sys/class/thermal/thermal_zone0/temp")
try:
    temp = round(int(raw_temp) / 1000, 1) if raw_temp is not None else None
except ValueError:
    temp = None
uptime = read("/proc/uptime")
print(json.dumps({"hostname": socket.gethostname(), "os": os_name,
                  "arch": platform.machine(), "python": platform.python_version(),
                  "uptime_s": int(float(uptime.split()[0])) if uptime else None,
                  "memory_total_kib": memory.get("MemTotal"),
                  "memory_available_kib": memory.get("MemAvailable"),
                  "disk_total_bytes": disk.total, "disk_free_bytes": disk.free,
                  "load_1": load_1, "temperature_c": temp}, ensure_ascii=False), flush=True)
'''

_GPIO_SCRIPT = '''import json, sys
pin, action = int(sys.argv[1]), sys.argv[2]
def emit(kind, **data):
    print(json.dumps({"kind": kind, **data}, ensure_ascii=False), flush=True)
try:
    from gpiozero import Button, LED
except ImportError:
    emit("error", message="Pi側にGPIO Zeroがありません。OSのパッケージを確認してください。")
    sys.exit(2)
device = None
try:
    if action == "read":
        device = Button(pin, pull_up=True)
        emit("read", pressed=bool(device.is_pressed))
    elif action == "on":
        device = LED(pin)
        device.on()
        emit("on")
        for command in sys.stdin:
            if command.strip() == "OFF":
                device.off()
                emit("off")
                break
    else:
        raise ValueError("Invalid GPIO action")
except Exception as error:
    emit("error", message="GPIOを操作できません: " + str(error)[:200])
    sys.exit(2)
finally:
    if device is not None:
        if action == "on":
            device.off()
        device.close()
'''


def validate_gpio_pin(pin):
    if type(pin) is not int or pin not in GPIO_PINS:
        raise ValueError("この版で使用できるGPIO番号を選んでください。")
    return pin


def parse_system_info(raw):
    if len(raw) > 8192:
        raise ValueError("Pi情報の応答が長すぎます。")
    try:
        data = json.loads(raw)
    except (UnicodeError, ValueError) as error:
        raise ValueError("Pi情報を読み取れません。") from error
    if not isinstance(data, dict):
        raise ValueError("Pi情報の形式が正しくありません。")
    for key in ("hostname", "os", "arch", "python"):
        value = data.get(key)
        if not isinstance(value, str) or not value or len(value) > 200 or any(ord(c) < 32 for c in value):
            raise ValueError("Pi情報の形式が正しくありません。")
    for key in ("uptime_s", "memory_total_kib", "memory_available_kib", "disk_total_bytes", "disk_free_bytes"):
        value = data.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("Pi情報の数値が正しくありません。")
    temp = data.get("temperature_c")
    if temp is not None and (type(temp) not in (int, float) or not -50 <= temp <= 150):
        raise ValueError("温度の値が正しくありません。")
    load = data.get("load_1")
    if load is not None and (type(load) not in (int, float) or not 0 <= load <= 1000):
        raise ValueError("CPU負荷の値が正しくありません。")
    return data


def _command(script, *args):
    return " ".join(["python3", "-u", "-c", shlex.quote(script), *(shlex.quote(str(arg)) for arg in args)])


class PiToolRunner:
    def __init__(self, ssh_executable=None):
        self.ssh_executable = ssh_executable
        self.events = queue.Queue(maxsize=32)
        self.busy = False
        self.request_id = 0
        self.process = None
        self._thread = None
        self._operation = None
        self._stop_requested = threading.Event()
        self._stop_timer = None
        self._lock = threading.Lock()

    def start(self, target, operation, pin=None):
        if operation not in ("system", "read", "on"):
            raise ValueError("Pi操作の種類が正しくありません。")
        if operation != "system":
            validate_gpio_pin(pin)
        executable = self.ssh_executable or shutil.which("ssh")
        if executable is None:
            raise RuntimeError("OpenSSH クライアントが見つかりません。")
        if target.key_path and not os.path.isfile(target.key_path):
            raise ValueError("指定した秘密鍵ファイルが見つかりません。")
        # Validate the target with the same policy used by connection checks.
        ssh_base_arguments(target, executable)
        with self._lock:
            if self.busy:
                raise RuntimeError("Pi操作が進行中です。")
            self.busy = True
            self.request_id += 1
            request_id = self.request_id
            self._operation = operation
            self._stop_requested = threading.Event()
            self._stop_timer = None
        self._thread = threading.Thread(
            target=self._run, args=(request_id, target, executable, operation, pin), daemon=True,
        )
        self._thread.start()
        return request_id

    def _emit(self, request_id, kind, value):
        try:
            self.events.put_nowait((request_id, kind, value))
        except queue.Full:
            self.events.get_nowait()
            self.events.put_nowait((request_id, kind, value))

    @staticmethod
    def _terminate(process, signum=signal.SIGTERM):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signum)
            except ProcessLookupError:
                pass

    def _run(self, request_id, target, executable, operation, pin):
        process = None
        status, message = "failed", "Pi操作を開始できませんでした。"
        remote_error = False
        on_acknowledged = False
        timer = None
        try:
            script = _INFO_SCRIPT if operation == "system" else _GPIO_SCRIPT
            command = _command(script, *((pin, operation) if operation != "system" else ()))
            with tempfile.TemporaryFile() as error_file:
                process = subprocess.Popen(
                    [*ssh_base_arguments(target, executable), command],
                    stdin=subprocess.PIPE if operation == "on" else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=error_file, start_new_session=True,
                )
                with self._lock:
                    self.process = process
                if self._stop_requested.is_set():
                    if operation == "on":
                        self._send_off(process)
                    else:
                        self._terminate(process)
                timer = threading.Timer(20, self._terminate, args=(process,))
                timer.daemon = True
                timer.start()
                line = process.stdout.readline(8193)
                timer.cancel()
                timer = None
                if len(line) > 8192:
                    raise ValueError("Pi操作の応答が長すぎます。")
                if not line:
                    error_file.seek(0)
                    kind, description = classify_ssh_error(error_file.read(4096).decode("utf-8", "replace"))
                    raise RuntimeError(description if kind != "failed" else "Piから応答がありません。")
                if operation == "system":
                    info = parse_system_info(line.decode("utf-8", "replace"))
                    self._emit(request_id, "system", info)
                    status, message = "success", "Pi情報を取得しました。"
                else:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("GPIOの応答形式が正しくありません。")
                    kind = event.get("kind")
                    if kind == "error":
                        remote_error = True
                        raise RuntimeError(str(event.get("message", "GPIOを操作できません。"))[:250])
                    if operation == "read" and kind == "read" and type(event.get("pressed")) is bool:
                        self._emit(request_id, "read", (pin, event["pressed"]))
                        status, message = "success", "入力を読み取りました。"
                    elif operation == "on" and kind == "on":
                        on_acknowledged = True
                        self._emit(request_id, "on", pin)
                        if self._stop_requested.is_set():
                            self._send_off(process)
                        line = process.stdout.readline(4097)
                        if len(line) <= 4096 and line:
                            event = json.loads(line)
                            if isinstance(event, dict) and event.get("kind") == "off":
                                self._emit(request_id, "off", pin)
                                status, message = "off", "PiがGPIO出力OFFを確認しました。"
                            else:
                                status, message = "unknown", "PiのGPIO出力OFFを確認できません。"
                        else:
                            status, message = "unknown", "通信が切れ、PiのGPIO出力状態は不明です。"
                    else:
                        raise ValueError("GPIOの応答形式が正しくありません。")
                if operation != "on":
                    process.wait(timeout=3)
                    if process.returncode != 0 and status == "success":
                        status, message = "failed", "Pi操作の終了を確認できません。"
        except (OSError, RuntimeError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired) as error:
            status = ("unknown" if operation == "on" and process is not None
                      and (on_acknowledged or not remote_error) else "failed")
            message = str(error)
        finally:
            if timer is not None:
                timer.cancel()
            if process is not None:
                if process.poll() is None:
                    self._terminate(process)
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        self._terminate(process, signal.SIGKILL)
                        process.wait()
                if process.stdout is not None:
                    process.stdout.close()
                if process.stdin is not None:
                    process.stdin.close()
            with self._lock:
                self.process = None
                self.busy = False
                self._operation = None
                stop_timer = self._stop_timer
                self._stop_timer = None
            if stop_timer is not None:
                stop_timer.cancel()
            self._emit(request_id, "done", (status, message))

    @staticmethod
    def _send_off(process):
        try:
            process.stdin.write(b"OFF\n")
            process.stdin.flush()
        except (OSError, ValueError):
            pass

    def stop(self):
        with self._lock:
            if not self.busy:
                return
            self._stop_requested.set()
            process = self.process
            operation = self._operation
        if process is None:
            return
        if operation == "on":
            self._send_off(process)
            with self._lock:
                if self._stop_timer is None:
                    timer = threading.Timer(8, self._terminate, args=(process,))
                    timer.daemon = True
                    self._stop_timer = timer
                    timer.start()
        else:
            self._terminate(process)

    def shutdown(self):
        self.stop()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        if thread is not None and thread.is_alive():
            with self._lock:
                process = self.process
            if process is not None:
                self._terminate(process, signal.SIGKILL)
            thread.join(timeout=2)
