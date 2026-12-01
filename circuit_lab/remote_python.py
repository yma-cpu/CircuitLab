"""Transfer a Python file or an explicit project snapshot to a Raspberry Pi."""

import base64
import codecs
import json
import os
import queue
import selectors
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path, PurePosixPath

from circuit_lab.pi_targets import validate_target
from circuit_lab.project_transfer import build_project_plan
from circuit_lab.ssh_probe import classify_ssh_error, ssh_base_arguments


# Both scripts are fixed application code. User text is passed only as quoted argv.
_PREPARE_SCRIPT = '''import json, pathlib, sys
base = pathlib.Path(sys.argv[1])
token = sys.argv[2]
files = json.loads(sys.argv[3])
run_root = base / ".circuitlab" / "runs"
run_root.mkdir(mode=0o700, parents=True, exist_ok=True)
destination = run_root / token
destination.mkdir(mode=0o700)
for name in files:
    parts = pathlib.PurePosixPath(name).parts
    if not parts or any(part in ("", ".", "..") for part in parts) or name.startswith("/"):
        raise ValueError("Invalid project path")
    (destination / pathlib.Path(*parts)).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
print("READY", flush=True)
'''

_RUN_SCRIPT = '''import base64, json, os, selectors, signal, subprocess, sys, threading
path, token = sys.argv[1:3]
write_lock = threading.Lock()
stopped = threading.Event()
def emit(kind, **data):
    with write_lock:
        print(json.dumps({"kind": kind, **data}, ensure_ascii=False), flush=True)
child = subprocess.Popen([sys.executable, "-u", path], cwd=os.path.dirname(path),
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
emit("started", pid=child.pid)
def control():
    requested = False
    for line in sys.stdin:
        if line.strip() == "STOP " + token:
            requested = True
            break
    else:
        # SSH input closed: request termination, but the client must not claim success.
        if child.poll() is not None:
            return
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    if requested:
        stopped.set()
        emit("stop_received")
    try:
        child.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
threading.Thread(target=control, daemon=True).start()
selector = selectors.DefaultSelector()
selector.register(child.stdout, selectors.EVENT_READ, "stdout")
selector.register(child.stderr, selectors.EVENT_READ, "stderr")
while selector.get_map():
    for key, _ in selector.select():
        chunk = os.read(key.fileobj.fileno(), 1024)
        if chunk:
            emit("output", stream=key.data,
                 data=base64.b64encode(chunk).decode("ascii"))
        else:
            selector.unregister(key.fileobj)
            key.fileobj.close()
code = child.wait()
emit("done", code=code, stopped=stopped.is_set())
'''


class _Cancelled(Exception):
    pass


def remote_file_path(target, token):
    validate_target(
        target.name, target.host, target.port, target.user, target.key_path,
        target.remote_dir, target.id,
    )
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise ValueError("実行IDが正しくありません。")
    return str(PurePosixPath(target.remote_dir) / ".circuitlab" / "runs" / token / "program.py")


def _sftp_quote(value):
    """Quote one path in an OpenSSH SFTP batch command."""
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("転送パスに改行や制御文字は使えません。")
    quoted = value.replace("\\", "\\\\").replace('"', '\\"')
    for char in "*?[]":
        quoted = quoted.replace(char, "\\" + char)
    return '"' + quoted + '"'


def sftp_arguments(target, executable="sftp"):
    validate_target(
        target.name, target.host, target.port, target.user, target.key_path,
        target.remote_dir, target.id,
    )
    host = f"[{target.host}]" if ":" in target.host else target.host
    args = [
        executable, "-q", "-b", "-", "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "PreferredAuthentications=publickey",
        "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
        "-o", "ConnectTimeout=5", "-o", "ConnectionAttempts=1",
        "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
        "-o", "ControlMaster=no", "-o", "ControlPath=none",
        "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
        "-P", str(target.port),
    ]
    if target.key_path:
        args.extend(["-o", "IdentitiesOnly=yes", "-i", target.key_path])
    return [*args, f"{target.user}@{host}"]


def _remote_command(script, *arguments):
    return " ".join(["python3", "-u", "-c", shlex.quote(script),
                     *(shlex.quote(str(arg)) for arg in arguments)])


class RemotePythonRunner:
    def __init__(self, ssh_executable=None, sftp_executable=None):
        self.ssh_executable = ssh_executable
        self.sftp_executable = sftp_executable
        self.events = queue.Queue(maxsize=256)
        self.dropped_chunks = 0
        self.run_id = 0
        self.busy = False
        self.process = None
        self._phase = None
        self._thread = None
        self._cancel = threading.Event()
        self._active_token = None
        self._stop_timer = None
        self._stop_sent = False
        self._lock = threading.Lock()

    def start(self, path, target):
        return self._start(path, target, None)

    def start_project(self, plan, target):
        plan = build_project_plan(plan.root, plan.entrypoint, plan.files)
        return self._start(plan.root / plan.entrypoint, target, plan)

    def _start(self, path, target, plan):
        path = Path(path)
        if path.suffix.lower() != ".py" or not path.is_file():
            raise ValueError("保存済みのPythonファイル（.py）を選んでください。")
        validate_target(
            target.name, target.host, target.port, target.user, target.key_path,
            target.remote_dir, target.id,
        )
        ssh = self.ssh_executable or shutil.which("ssh")
        sftp = self.sftp_executable or shutil.which("sftp")
        if ssh is None or sftp is None:
            raise RuntimeError("OpenSSH の ssh と sftp が必要です。")
        if target.key_path and not Path(target.key_path).is_file():
            raise ValueError("指定した秘密鍵ファイルが見つかりません。")
        with self._lock:
            if self.busy:
                raise RuntimeError("Raspberry Piで実行中です。")
            self.busy = True
            self.run_id += 1
            run_id = self.run_id
            self._cancel = threading.Event()
            self._phase = "prepare"
            token = uuid.uuid4().hex
            self._active_token = token
            self._stop_timer = None
            self._stop_sent = False
        self._thread = threading.Thread(
            target=self._run, args=(run_id, path, target, ssh, sftp, token, plan),
            daemon=True,
        )
        self._thread.start()
        return run_id

    def _emit(self, event):
        try:
            self.events.put_nowait(event)
        except queue.Full:
            dropped = self.events.get_nowait()
            if dropped[1] == "output":
                self.dropped_chunks += 1
            self.events.put_nowait(event)

    @staticmethod
    def _terminate(process, signum=signal.SIGTERM):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signum)
            except ProcessLookupError:
                pass

    def _set_process(self, process, phase):
        with self._lock:
            self.process = process
            self._phase = phase
        if self._cancel.is_set():
            self._terminate(process)

    def _command(self, args, input_data, timeout, phase):
        if self._cancel.is_set():
            raise _Cancelled
        with tempfile.TemporaryFile() as output_file, tempfile.TemporaryFile() as error_file:
            process = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=output_file, stderr=error_file,
                start_new_session=True,
            )
            self._set_process(process, phase)
            try:
                try:
                    process.communicate(input=input_data, timeout=timeout)
                except subprocess.TimeoutExpired:
                    self._terminate(process)
                    try:
                        process.communicate(timeout=1)
                    except subprocess.TimeoutExpired:
                        self._terminate(process, signal.SIGKILL)
                        process.communicate()
                    if self._cancel.is_set():
                        raise _Cancelled
                    raise TimeoutError("接続または転送が時間内に完了しませんでした。")
                if self._cancel.is_set():
                    raise _Cancelled
                output_file.seek(0)
                error_file.seek(0)
                return process.returncode, output_file.read(4096), error_file.read(4096)
            finally:
                with self._lock:
                    if self.process is process:
                        self.process = None

    def _check_result(self, result, fallback):
        code, output, error = result
        if code:
            kind, message = classify_ssh_error(error.decode("utf-8", "replace"))
            raise RuntimeError(message if kind != "failed" else fallback)
        return output

    def _run(self, run_id, path, target, ssh, sftp, token, plan=None):
        outcome = ("failed", None, "遠隔実行を開始できませんでした。")
        try:
            remote_root = PurePosixPath(target.remote_dir) / ".circuitlab" / "runs" / token
            files = plan.files if plan is not None else (Path("program.py"),)
            remote_path = str(remote_root / (plan.entrypoint if plan is not None else "program.py"))
            self._emit((run_id, "stage", "転送先を準備中"))
            command = _remote_command(
                _PREPARE_SCRIPT, target.remote_dir, token,
                json.dumps([item.as_posix() for item in files], ensure_ascii=False),
            )
            result = self._command(
                [*ssh_base_arguments(target, ssh), command], None, 15, "prepare",
            )
            ready = self._check_result(result, "転送先を作成できません。Pi側のパスと権限を確認してください。")
            if ready.strip() != b"READY":
                raise RuntimeError("転送先を確認できませんでした。")
            with tempfile.TemporaryDirectory(prefix="circuitlab-transfer-") as temporary:
                batch_lines = []
                transfer_bytes = 0
                for relative in files:
                    source = plan.root / relative if plan is not None else path
                    if plan is not None and (
                        source.is_symlink() or not source.is_file()
                        or not source.resolve().is_relative_to(plan.root)
                        or any((plan.root / parent).is_symlink() for parent in relative.parents if parent != Path("."))
                    ):
                        raise ValueError("転送対象が変更されました。ファイル一覧を確認してください。")
                    staged = Path(temporary) / relative
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, staged)
                    transfer_bytes += staged.stat().st_size
                    if plan is not None and transfer_bytes > 50 * 1024 * 1024:
                        raise ValueError("転送対象が50MiBを超えました。ファイル一覧を確認してください。")
                    batch_lines.append(
                        f"put {_sftp_quote(str(staged))} {_sftp_quote(str(remote_root / relative.as_posix()))}\n"
                    )
                if self._cancel.is_set():
                    raise _Cancelled
                self._emit((run_id, "stage", f"SFTPで{len(files)}件を転送中"))
                batch = "".join(batch_lines).encode("utf-8")
                transfer_timeout = min(600, max(120, 30 + transfer_bytes // (128 * 1024)))
                self._check_result(
                    self._command(sftp_arguments(target, sftp), batch, transfer_timeout, "transfer"),
                    "ファイル転送に失敗しました。接続と保存先の権限を確認してください。",
                )
            self._emit((run_id, "stage", "転送完了"))
            if self._cancel.is_set():
                raise _Cancelled
            self._emit((run_id, "stage", "Piで実行中"))
            outcome = self._execute(run_id, target, ssh, remote_path, token)
        except _Cancelled:
            outcome = ("cancelled", None, "転送または準備を中断しました。")
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            outcome = ("failed", None, str(error))
        finally:
            with self._lock:
                self.busy = False
                self.process = None
                self._phase = None
                self._active_token = None
                timer = self._stop_timer
                self._stop_timer = None
                self._stop_sent = False
            if timer is not None:
                timer.cancel()
            self._emit((run_id, "done", outcome))

    def _execute(self, run_id, target, ssh, remote_path, token):
        if self._cancel.is_set():
            raise _Cancelled
        command = _remote_command(_RUN_SCRIPT, remote_path, token)
        process = subprocess.Popen(
            [*ssh_base_arguments(target, ssh), command], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
            start_new_session=True,
        )
        self._set_process(process, "run")
        cancelled_during_start = self._cancel.is_set()
        ssh_errors = bytearray()

        def read_errors():
            for chunk in iter(lambda: process.stderr.read(1024), b""):
                if len(ssh_errors) < 4096:
                    ssh_errors.extend(chunk[:4096 - len(ssh_errors)])

        error_thread = threading.Thread(target=read_errors, daemon=True)
        error_thread.start()
        started = False
        finished = None
        decoders = {
            name: codecs.getincrementaldecoder("utf-8")("replace")
            for name in ("stdout", "stderr")
        }
        try:
            if cancelled_during_start:
                return "unknown", None, "SSH開始中に中断しました。Piの停止状態は未確認です。"
            while True:
                line = process.stdout.readline(8192)
                if not line:
                    break
                if not line.endswith(b"\n"):
                    self._terminate(process)
                    return ("unknown" if started else "failed", None, "遠隔実行の応答が長すぎます。停止状態は未確認です。")
                try:
                    event = json.loads(line)
                except (UnicodeError, ValueError):
                    self._terminate(process)
                    return ("unknown" if started else "failed", None, "遠隔実行の応答を読み取れません。停止状態は未確認です。")
                kind = event.get("kind") if isinstance(event, dict) else None
                if kind == "started" and isinstance(event.get("pid"), int):
                    started = True
                    self._emit((run_id, "started", event["pid"]))
                elif kind == "output" and event.get("stream") in ("stdout", "stderr"):
                    try:
                        raw = base64.b64decode(event["data"], validate=True)
                        data = decoders[event["stream"]].decode(raw)
                    except (KeyError, ValueError, TypeError):
                        continue
                    if data:
                        self._emit((run_id, "output", (event["stream"], data)))
                elif kind == "stop_received":
                    self._emit((run_id, "stage", "Piが停止要求を受信"))
                elif kind == "done" and isinstance(event.get("code"), int):
                    finished = (event["code"], event.get("stopped") is True)
            for stream, decoder in decoders.items():
                remainder = decoder.decode(b"", final=True)
                if remainder:
                    self._emit((run_id, "output", (stream, remainder)))
            process.wait()
            error_thread.join(timeout=1)
            if started and finished is not None and process.returncode == 0:
                code, stopped = finished
                status = "stopped" if stopped else "success" if code == 0 else "failed"
                message = (
                    "Piのプロセス停止を確認しました。" if stopped
                    else "正常終了しました。" if code == 0 else "異常終了しました。"
                )
                return status, code, message
            kind, message = classify_ssh_error(ssh_errors.decode("utf-8", "replace"))
            if started:
                return "unknown", None, "SSH通信が終了しました。Piのプロセス停止は確認できません。"
            return "failed", None, message if kind != "failed" else "Piで実行を開始できませんでした。"
        finally:
            if process.poll() is None:
                self._terminate(process)
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self._terminate(process, signal.SIGKILL)
                    process.wait()
            process.stdout.close()
            process.stderr.close()
            process.stdin.close()
            error_thread.join(timeout=1)
            with self._lock:
                if self.process is process:
                    self.process = None

    def stop(self):
        with self._lock:
            if not self.busy:
                return
            process = self.process
            phase = self._phase
            token = self._active_token
            if phase != "run" or process is None:
                self._cancel.set()
            elif self._stop_sent:
                return
            else:
                self._stop_sent = True
        if process is None:
            return
        if phase != "run":
            self._terminate(process)
            return
        # The remote wrapper must acknowledge this request and report child exit.
        try:
            process.stdin.write(f"STOP {token}\n".encode("ascii"))
            process.stdin.flush()
        except (OSError, ValueError):
            self._terminate(process)
        with self._lock:
            if self._stop_timer is None:
                timer = threading.Timer(8, self._force_stop_if_running, args=(process,))
                timer.daemon = True
                self._stop_timer = timer
                timer.start()

    @classmethod
    def _force_stop_if_running(cls, process):
        if process.poll() is not None:
            return
        cls._terminate(process)
        timer = threading.Timer(1, cls._terminate, args=(process, signal.SIGKILL))
        timer.daemon = True
        timer.start()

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
