"""Arduino CLI serial monitor. The GUI only reads events from this class."""

import codecs
import os
import queue
import shutil
import signal
import subprocess
import threading


LINE_ENDINGS = {"なし": b"", "LF": b"\n", "CR": b"\r", "CRLF": b"\r\n"}
BAUD_RATES = (9600, 19200, 38400, 57600, 115200)


def encode_message(message, ending):
    if ending not in LINE_ENDINGS:
        raise ValueError("改行コードを選択してください。")
    return message.encode("utf-8") + LINE_ENDINGS[ending]


class SerialMonitor:
    def __init__(self, executable=None):
        self.executable = executable
        self.events = queue.Queue(maxsize=256)
        self.session_id = 0
        self.process = None
        self._busy = False
        self._stop_requested = threading.Event()
        self._outbound = queue.Queue(maxsize=64)
        self._lock = threading.Lock()
        self.dropped_chunks = 0
        self._thread = None
        self._writer = None

    @property
    def busy(self):
        with self._lock:
            return self._busy

    def connect(self, port, fqbn, baudrate, protocol="serial"):
        if not port or not fqbn:
            raise ValueError("ポートとボード / FQBN を選択してください。")
        if protocol != "serial":
            raise ValueError("シリアル通信のポートを選択してください。")
        if baudrate not in BAUD_RATES:
            raise ValueError("通信速度を選択してください。")
        executable = self.executable or shutil.which("arduino-cli")
        if executable is None:
            raise RuntimeError("Arduino CLI が見つかりません。")
        with self._lock:
            if self._busy:
                raise RuntimeError("シリアルモニターは接続中です。")
            self._busy = True
            self._stop_requested = threading.Event()
            self._outbound = queue.Queue(maxsize=64)
            self.session_id += 1
            session_id = self.session_id
            stop_requested = self._stop_requested
        self._thread = threading.Thread(
            target=self._run,
            args=(session_id, executable, port, fqbn, baudrate, protocol, stop_requested),
            daemon=True,
        )
        self._thread.start()
        return session_id

    def send(self, message, ending):
        data = encode_message(message, ending)
        if not data:
            return
        if len(data) > 4_096:
            raise ValueError("1 回の送信は 4096 バイトまでです。")
        with self._lock:
            if not self._busy or self._stop_requested.is_set():
                raise RuntimeError("シリアルモニターに接続してください。")
            outbound = self._outbound
        try:
            outbound.put_nowait(data)
        except queue.Full as error:
            raise RuntimeError("送信待ちがいっぱいです。少し待ってから送信してください。") from error

    def disconnect(self):
        self._stop_requested.set()
        with self._lock:
            process = self.process
            outbound = self._outbound
        self._wake_writer(outbound)
        if process is not None and process.poll() is None:
            self._terminate(process)

    def shutdown(self, timeout=2.0):
        """Disconnect and wait for monitor and writer threads during app exit."""
        self.disconnect()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        if thread is not None and thread.is_alive():
            with self._lock:
                process = self.process
            if process is not None:
                self._kill_if_running(process)
            thread.join(timeout=timeout)
        writer = self._writer
        if writer is not None and writer.is_alive():
            writer.join(timeout=timeout)

    @staticmethod
    def _wake_writer(outbound):
        while True:
            try:
                outbound.put_nowait(None)
                return
            except queue.Full:
                try:
                    outbound.get_nowait()
                except queue.Empty:
                    continue

    def _emit(self, session_id, kind, value):
        event = (session_id, kind, value)
        while True:
            try:
                self.events.put_nowait(event)
                return
            except queue.Full:
                try:
                    dropped = self.events.get_nowait()
                except queue.Empty:
                    continue
                if dropped[1] == "data":
                    self.dropped_chunks += 1

    def _run(self, session_id, executable, port, fqbn, baudrate, protocol, stop_requested):
        process = None
        status = 1
        try:
            process = subprocess.Popen(
                [
                    executable, "monitor", "--port", port, "--fqbn", fqbn,
                    "--protocol", protocol, "--config", f"baudrate={baudrate}",
                    "--raw", "--quiet", "--timestamp", "--no-color",
                ],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0, start_new_session=True,
            )
            with self._lock:
                self.process = process
                outbound = self._outbound
            if stop_requested.is_set():
                self._terminate(process)
            else:
                self._emit(session_id, "connected", port)
            writer = threading.Thread(
                target=self._write_input,
                args=(session_id, process, outbound, stop_requested), daemon=True,
            )
            self._writer = writer
            writer.start()
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = process.stdout.read(1024)
                if not chunk:
                    break
                decoded = decoder.decode(chunk)
                if decoded:
                    self._emit(session_id, "data", decoded)
            remaining = decoder.decode(b"", final=True)
            if remaining:
                self._emit(session_id, "data", remaining)
            status = process.wait()
        except OSError as error:
            self._emit(session_id, "error", f"シリアル通信を開始できません: {error}")
        finally:
            expected = stop_requested.is_set()
            stop_requested.set()
            self._wake_writer(self._outbound)
            if process is not None:
                if process.poll() is None:
                    self._terminate(process)
                    status = process.wait()
                process.stdin.close()
                process.stdout.close()
            with self._lock:
                self.process = None
                self._busy = False
            self._emit(session_id, "done", (status, expected))

    def _write_input(self, session_id, process, outbound, stop_requested):
        while True:
            data = outbound.get()
            if data is None or stop_requested.is_set():
                return
            try:
                remaining = memoryview(data)
                while remaining and not stop_requested.is_set():
                    written = process.stdin.write(remaining)
                    if not written:
                        raise OSError("送信先が応答しません。")
                    remaining = remaining[written:]
            except (OSError, ValueError) as error:
                if not stop_requested.is_set():
                    self._emit(session_id, "error", f"送信できません: {error}")
                return

    @staticmethod
    def _terminate(process):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        timer = threading.Timer(1.0, SerialMonitor._kill_if_running, args=(process,))
        timer.daemon = True
        timer.start()

    @staticmethod
    def _kill_if_running(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
