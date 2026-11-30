import json
import queue
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from circuit_lab.app import CircuitLabApp
from circuit_lab.pi_targets import targets_from_settings, validate_target
from circuit_lab.settings import load_settings, save_settings
from circuit_lab.ssh_probe import SshProbe, _REMOTE_SCRIPT, parse_device_info, ssh_arguments


INFO = {
    "hostname": "raspberrypi", "os": "Raspberry Pi OS", "arch": "aarch64",
    "python": "3.12.1", "user": "maker", "home": "/home/maker",
}


class PiTargetTests(unittest.TestCase):
    def target(self, **changes):
        data = dict(name="工作用Pi", host="pi.local", port=22, user="maker",
                    key_path="", remote_dir="/home/maker/CircuitLab")
        data.update(changes)
        return validate_target(**data)

    def test_save_restore_multiple_targets_without_credentials(self):
        first = self.target()
        second = self.target(name="予備", host="192.168.1.20", port=2222)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            save_settings({"theme": "cyberpunk", "last_project": None,
                           "pi_targets": [first.to_dict(), second.to_dict()]}, path)
            loaded = load_settings(path)
            self.assertEqual(targets_from_settings(loaded["pi_targets"]), [first, second])
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("password", content)
            self.assertNotIn("private_key_data", content)

    def test_invalid_destination_is_rejected(self):
        invalid = (
            {"host": "-oProxyCommand=evil"}, {"host": "pi.local;whoami"},
            {"host": "a..b"}, {"host": ""}, {"host": "192.168.1.999"},
            {"port": "bad"}, {"port": 65536}, {"port": True}, {"port": "999999"},
            {"user": "-root"}, {"user": "a b"},
            {"key_path": "relative/key"}, {"remote_dir": "relative"},
            {"remote_dir": "/home/../root"}, {"name": "bad\nname"},
            {"user": None},
        )
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.target(**change)

    def test_corrupt_saved_entries_are_ignored(self):
        good = self.target()
        entries = [good.to_dict(), {**good.to_dict(), "host": "bad host"},
                   good.to_dict(), {"password": "secret"}]
        self.assertEqual(targets_from_settings(entries), [good])

    def test_ssh_arguments_keep_host_verification_and_no_shell(self):
        target = self.target(key_path="/tmp/id_ed25519")
        args = ssh_arguments(target, "ssh")
        self.assertEqual(args[-3:], ["pi.local", "python3", "-"])
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("BatchMode=yes", args)
        self.assertIn("PreferredAuthentications=publickey", args)
        self.assertIn("ControlPath=none", args)
        self.assertEqual(args[args.index("-p") + 1], "22")
        self.assertEqual(args[args.index("-i") + 1], "/tmp/id_ed25519")
        with self.assertRaises(ValueError):
            ssh_arguments(SimpleNamespace(**{**target.to_dict(), "host": "-bad"}))

    def test_info_parse_rejects_missing_or_control_data(self):
        self.assertEqual(parse_device_info(json.dumps(INFO)), INFO)
        for output in ("not json", json.dumps({"hostname": "pi"}),
                       json.dumps({**INFO, "os": "bad\nline"})):
            with self.assertRaises(ValueError):
                parse_device_info(output)

    def test_device_info_script_runs_with_python(self):
        result = subprocess.run(
            [sys.executable, "-"], input=_REMOTE_SCRIPT, capture_output=True,
            text=True, check=True,
        )
        self.assertEqual(set(parse_device_info(result.stdout)), set(INFO))


class SshProbeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.target = validate_target("Pi", "pi.local", 22, "maker", "", "/home/maker/CircuitLab")

    def fake_ssh(self, body):
        path = Path(self.temporary.name) / "fake-ssh"
        path.write_text(f"#!{sys.executable}\nimport json, sys, time\n" + body, encoding="utf-8")
        path.chmod(0o700)
        return str(path)

    def test_success_is_one_shot_and_reports_info(self):
        executable = self.fake_ssh(f"print({json.dumps(INFO)!r})\n")
        probe = SshProbe(executable)
        request_id = probe.start(self.target)
        event = probe.events.get(timeout=3)
        self.assertEqual(event, (request_id, "verified", "接続確認に成功しました。", INFO))
        probe.shutdown()
        self.assertFalse(probe.busy)
        self.assertIsNone(probe.process)
        self.assertFalse(probe._thread.is_alive())

    def test_auth_and_host_key_failures_are_sanitized(self):
        for line, expected in (
            ("Permission denied (publickey).", "auth_failed"),
            ("No ED25519 host key is known for pi.local", "host_key_unknown"),
            ("REMOTE HOST IDENTIFICATION HAS CHANGED!", "host_key_changed"),
            ("Connection reset by peer", "network_lost"),
            ("sh: python3: command not found", "remote_python_missing"),
        ):
            with self.subTest(line=line):
                executable = self.fake_ssh(f"print({line!r}, file=sys.stderr)\nsys.exit(255)\n")
                probe = SshProbe(executable)
                probe.start(self.target)
                event = probe.events.get(timeout=3)
                self.assertEqual(event[1], expected)
                self.assertNotIn("pi.local", event[2])
                self.assertIsNone(event[3])
                probe.shutdown()

    def test_timeout_and_cancel_release_process(self):
        executable = self.fake_ssh("while True: time.sleep(1)\n")
        probe = SshProbe(executable, timeout=0.1)
        probe.start(self.target)
        self.assertEqual(probe.events.get(timeout=3)[1], "timeout")
        probe.shutdown()
        self.assertFalse(probe._thread.is_alive())
        probe = SshProbe(executable)
        probe.start(self.target)
        deadline = time.monotonic() + 2
        while probe.process is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNotNone(probe.process)
        process = probe.process
        probe.cancel()
        self.assertEqual(probe.events.get(timeout=3)[1], "cancelled")
        probe.shutdown()
        self.assertIsNotNone(process.poll())
        self.assertFalse(probe._thread.is_alive())

    def test_excessive_remote_output_is_rejected(self):
        executable = self.fake_ssh("print('x' * 20000)\n")
        probe = SshProbe(executable)
        probe.start(self.target)
        event = probe.events.get(timeout=3)
        self.assertEqual(event[1], "invalid_info")
        self.assertIn("長すぎます", event[2])
        probe.shutdown()

    def test_missing_client_and_key_file(self):
        probe = SshProbe(executable=None)
        with patch("circuit_lab.ssh_probe.shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "OpenSSH"):
                probe.start(self.target)
        with self.assertRaisesRegex(ValueError, "秘密鍵"):
            SshProbe("ssh").start(validate_target(
                "Pi", "pi.local", 22, "maker", "/not/a/key", "/home/maker/CircuitLab",
            ))


class PiUiLogicTests(unittest.TestCase):
    def test_python_file_keeps_pi_mode_and_saves_as_py(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "hello.py"
            path.write_text("print('hello')\n", encoding="utf-8")
            fake = SimpleNamespace(
                active_run_mode=None, path=None, mode="pi", target=Mock(),
                _on_target_changed=Mock(), _replace_text=Mock(),
            )
            CircuitLabApp._open_path(fake, path, confirmed=True)
            fake.target.set.assert_called_once_with("Raspberry Pi")
            fake = SimpleNamespace(
                path=path, mode="pi", active_run_mode=None, serial_upload_pending=False,
                editor=SimpleNamespace(text=Mock()), dirty=True, project=None,
                _update_title=Mock(),
            )
            fake.editor.text.get.return_value = "print('saved')"
            self.assertTrue(CircuitLabApp.save_file(fake))
            self.assertEqual(path.read_text(encoding="utf-8"), "print('saved')")

    def test_pi_mode_has_no_local_run_action(self):
        fake = SimpleNamespace(
            mode="pi", pi_panel=Mock(), arduino_panel=Mock(),
            device_menu=Mock(), panel_windows={},
            run_button=Mock(), compile_button=Mock(), upload_button=Mock(), stop_button=Mock(),
            serial_monitor=SimpleNamespace(busy=False), serial_connect_button=Mock(),
            _update_target_label=Mock(), _refresh_highlight=Mock(), run_pi_code=Mock(),
        )
        CircuitLabApp._on_target_changed(fake)
        fake.pi_panel.pack.assert_called_once()
        fake.run_button.pack.assert_called_once()
        self.assertEqual(fake.run_button.configure.call_args.kwargs["text"], "Piで実行")
        fake.compile_button.pack_forget.assert_called_once()
        fake.serial_connect_button.configure.assert_called_with(state="disabled")

    def test_success_status_does_not_claim_persistent_connection(self):
        events = queue.Queue()
        events.put((1, "verified", "接続確認に成功しました。", INFO))
        fake = SimpleNamespace(
            pi_probe=SimpleNamespace(events=events), pi_request_id=1, pi_targets=["x"],
            pi_cancel_requested=False, pi_manager=None, active_run_mode=None,
            pi_switch_var=Mock(), _refresh_pi_manager=Mock(),
            _set_pi_state=lambda state, message: fake.pi_status.configure(text=message),
            target=Mock(), pi_choice=Mock(), pi_add_button=Mock(), pi_edit_button=Mock(),
            pi_delete_button=Mock(), pi_check_button=Mock(), pi_disconnect_button=Mock(),
            pi_status=Mock(), _write_console=Mock(),
        )
        CircuitLabApp._drain_pi_events(fake)
        self.assertIn("持続接続なし", fake.pi_status.configure.call_args.kwargs["text"])
        self.assertEqual(fake.pi_last_verified, INFO)

    def test_cancel_overrides_queued_success(self):
        events = queue.Queue()
        events.put((2, "verified", "接続確認に成功しました。", INFO))
        fake = SimpleNamespace(
            pi_probe=SimpleNamespace(events=events, cancel=Mock()), pi_request_id=2,
            pi_cancel_requested=False, pi_targets=["x"], pi_last_verified=None,
            active_run_mode=None, pi_switch_var=Mock(), _refresh_pi_manager=Mock(),
            _set_pi_state=lambda state, message: fake.pi_status.configure(text=message),
            target=Mock(), pi_choice=Mock(), pi_add_button=Mock(), pi_edit_button=Mock(),
            pi_delete_button=Mock(), pi_check_button=Mock(), pi_disconnect_button=Mock(),
            pi_status=Mock(), _write_console=Mock(),
        )
        CircuitLabApp.disconnect_pi(fake)
        CircuitLabApp._drain_pi_events(fake)
        self.assertIsNone(fake.pi_last_verified)
        self.assertIn("中断", fake.pi_status.configure.call_args.kwargs["text"])


if __name__ == "__main__":
    unittest.main()
