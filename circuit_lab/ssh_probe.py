"""One-shot OpenSSH check; it never leaves a persistent connection behind."""

import json
import os
import queue
import shutil
import signal
import subprocess
import tempfile
import threading

from circuit_lab.pi_targets import validate_target


_REMOTE_SCRIPT = '''import json, os, platform, pwd, socket
try:
    os_name = platform.freedesktop_os_release().get("PRETTY_NAME", platform.system())
except (AttributeError, OSError):
    os_name = platform.system()
account = pwd.getpwuid(os.geteuid())
print(json.dumps({"hostname": socket.gethostname(), "os": os_name,
                  "arch": platform.machine(), "python": platform.python_version(),
                  "user": account.pw_name, "home": account.pw_dir}), flush=True)
'''
_FIELDS = ("hostname", "os", "arch", "python", "user", "home")


def ssh_base_arguments(target, executable="ssh"):
    """Shared OpenSSH authentication and host-key policy."""
    validate_target(
        target.name, target.host, target.port, target.user, target.key_path,
        target.remote_dir, target.id,
    )
    args = [
        executable, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "PreferredAuthentications=publickey", "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "ConnectTimeout=5", "-o", "ConnectionAttempts=1",
        "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
        "-o", "NumberOfPasswordPrompts=0", "-o", "ControlMaster=no",
        "-o", "ControlPath=none", "-o", "ForwardAgent=no",
        "-o", "ClearAllForwardings=yes", "-p", str(target.port),
        "-l", target.user,
    ]
    if target.key_path:
        args.extend(["-o", "IdentitiesOnly=yes", "-i", target.key_path])
    return [*args, target.host]


def ssh_arguments(target, executable="ssh"):
    """Build an argv list without a local shell or user supplied remote command."""
    return [*ssh_base_arguments(target, executable), "python3", "-"]


def parse_device_info(output):
    if len(output) > 8192:
        raise ValueError("機器情報の応答が長すぎます。")
    try:
        data = json.loads(output)
    except json.JSONDecodeError as error:
        raise ValueError("機器情報をJSONとして読み取れません。") from error
    if not isinstance(data, dict) or any(
        not isinstance(data.get(field), str) or not data[field] or len(data[field]) > 200
        or any(ord(c) < 32 for c in data[field]) for field in _FIELDS
    ):
        raise ValueError("機器情報の項目が不足しているか、形式が正しくありません。")
    return {field: data[field] for field in _FIELDS}


def classify_ssh_error(stderr):
    lower = stderr.lower()
    if "remote host identification has changed" in lower or "offending" in lower:
        return "host_key_changed", "ホスト鍵が変更されました。接続を拒否しました。Piと鍵を確認してください。"
    if "no " in lower and "host key is known" in lower:
        return "host_key_unknown", "ホスト鍵が未登録です。Pi側の指紋を確認し、端末で初回接続してください。"
    if "host key verification failed" in lower:
        return "host_key_error", "ホスト鍵を検証できません。鍵の登録状態を確認してください。"
    if "permission denied" in lower or "authentication failed" in lower:
        return "auth_failed", "公開鍵認証に失敗しました。ユーザー名と鍵を確認してください。"
    if "python3: command not found" in lower or "python3: not found" in lower:
        return "remote_python_missing", "Pi側で python3 を実行できません。Pythonの導入状況を確認してください。"
    if any(word in lower for word in ("connection reset", "broken pipe", "connection closed")):
        return "network_lost", "通信が切断されました。Piとネットワークを確認してください。"
    if "timed out" in lower:
        return "timeout", "SSH接続が時間内に完了しませんでした。"
    return "failed", "SSH接続を確認できません。接続先、SSHサービス、ネットワークを確認してください。"


class SshProbe:
    def __init__(self, executable=None, timeout=12):
        self.executable = executable
        self.timeout = timeout
        self.events = queue.Queue(maxsize=8)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread = None
        self.process = None
        self.busy = False
        self.request_id = 0

    def start(self, target):
        executable = self.executable or shutil.which("ssh")
        if executable is None:
            raise RuntimeError("OpenSSH クライアントが見つかりません。")
        if target.key_path and not os.path.isfile(target.key_path):
            raise ValueError("指定した秘密鍵ファイルが見つかりません。")
        with self._lock:
            if self.busy:
                raise RuntimeError("SSH接続を確認中です。")
            self.busy = True
            self._cancel = threading.Event()
            self.request_id += 1
            request_id = self.request_id
            cancel = self._cancel
        self._thread = threading.Thread(
            target=self._run, args=(request_id, target, executable, cancel), daemon=True,
        )
        self._thread.start()
        return request_id

    @staticmethod
    def _terminate(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    @staticmethod
    def _kill(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def cancel(self):
        self._cancel.set()
        with self._lock:
            process = self.process
        if process is not None:
            self._terminate(process)

    def shutdown(self):
        self.cancel()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        if thread is not None and thread.is_alive():
            with self._lock:
                process = self.process
            if process is not None and process.poll() is None:
                self._kill(process)
            thread.join(timeout=2)

    def _run(self, request_id, target, executable, cancel):
        result = ("failed", "SSH接続を確認できません。", None)
        process = None
        try:
            if cancel.is_set():
                result = ("cancelled", "接続確認を中断しました。", None)
                return
            # Files keep a noisy remote host from filling the application's RAM.
            with tempfile.TemporaryFile() as output_file, tempfile.TemporaryFile() as error_file:
                process = subprocess.Popen(
                    ssh_arguments(target, executable), stdin=subprocess.PIPE,
                    stdout=output_file, stderr=error_file,
                    text=True, encoding="utf-8", errors="replace", start_new_session=True,
                )
                with self._lock:
                    self.process = process
                if cancel.is_set():
                    self._terminate(process)
                try:
                    process.communicate(input=_REMOTE_SCRIPT, timeout=self.timeout)
                except subprocess.TimeoutExpired:
                    self._terminate(process)
                    try:
                        process.communicate(timeout=1)
                    except subprocess.TimeoutExpired:
                        self._kill(process)
                        process.communicate()
                    result = ("timeout", "SSH接続が時間内に完了しませんでした。", None)
                else:
                    output_file.seek(0)
                    error_file.seek(0)
                    output_bytes = output_file.read(8193)
                    error = error_file.read(4096).decode("utf-8", "replace")
                    if cancel.is_set():
                        result = ("cancelled", "接続確認を中断しました。", None)
                    elif process.returncode:
                        kind, message = classify_ssh_error(error)
                        result = (kind, message, None)
                    elif len(output_bytes) > 8192:
                        result = ("invalid_info", "機器情報の応答が長すぎます。", None)
                    else:
                        try:
                            info = parse_device_info(output_bytes.decode("utf-8", "replace"))
                        except ValueError as parse_error:
                            result = ("invalid_info", str(parse_error), None)
                        else:
                            result = ("verified", "接続確認に成功しました。", info)
        except OSError:
            result = ("failed", "OpenSSH を起動できません。", None)
        finally:
            if process is not None and process.poll() is None:
                self._terminate(process)
                try:
                    process.communicate(timeout=1)
                except subprocess.TimeoutExpired:
                    self._kill(process)
                    process.communicate()
            with self._lock:
                self.process = None
                self.busy = False
            if cancel.is_set():
                result = ("cancelled", "接続確認を中断しました。", None)
            try:
                self.events.put_nowait((request_id, *result))
            except queue.Full:
                self.events.get_nowait()
                self.events.put_nowait((request_id, *result))
