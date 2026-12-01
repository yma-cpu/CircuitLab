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
from circuit_lab.pi_targets import validate_target
from circuit_lab.project_transfer import available_project_files, build_project_plan
from circuit_lab.remote_python import (
    RemotePythonRunner, _sftp_quote, remote_file_path, sftp_arguments,
)


def collect(runner, run_id):
    events = []
    while True:
        event = runner.events.get(timeout=8)
        if event[0] == run_id:
            events.append(event)
            if event[1] == "done":
                return events


class RemotePythonTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.remote_base = self.root / 'remote 日本語 "folder"'
        self.target = validate_target(
            "Pi", "circuit-pi.local", 22, "circuit", "", str(self.remote_base),
        )
        self.path = self.root / "日本語 file.py"
        self.ssh = self.root / "fake-ssh"
        self.sftp = self.root / "fake-sftp"
        self.ssh.write_text(
            f"#!{sys.executable}\n"
            "import os, shlex, sys\n"
            "args = shlex.split(sys.argv[-1])\n"
            "os.execv(sys.executable, [sys.executable, *args[1:]])\n",
            encoding="utf-8",
        )
        self.sftp.write_text(
            f"#!{sys.executable}\n"
            "import shlex, shutil, sys\n"
            "parts = shlex.split(sys.stdin.buffer.readline().decode('utf-8'))\n"
            "assert parts[0] == 'put'\n"
            "shutil.copyfile(parts[1], parts[2])\n",
            encoding="utf-8",
        )
        self.ssh.chmod(0o700)
        self.sftp.chmod(0o700)

    def runner(self):
        return RemotePythonRunner(str(self.ssh), str(self.sftp))

    def test_sftp_arguments_and_path_validation(self):
        args = sftp_arguments(self.target)
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("BatchMode=yes", args)
        self.assertEqual(args[-1], "circuit@circuit-pi.local")
        self.assertIn('\\"', _sftp_quote(str(self.remote_base)))
        self.assertIn('\\*', _sftp_quote('/tmp/a*b'))
        with self.assertRaises(ValueError):
            remote_file_path(self.target, "bad")
        with self.assertRaises(ValueError):
            _sftp_quote("bad\npath")

    def test_stop_during_ssh_start_is_not_lost_or_sent_twice(self):
        runner = self.runner()
        runner.busy = True
        runner._phase = "run"
        runner._active_token = "a" * 32
        runner.stop()
        self.assertTrue(runner._cancel.is_set())
        runner._cancel.clear()
        process = Mock()
        runner.process = process
        with patch("circuit_lab.remote_python.threading.Timer") as timer:
            runner.stop()
            runner.stop()
        process.stdin.write.assert_called_once_with(b"STOP " + b"a" * 32 + b"\n")
        timer.assert_called_once()

    def test_transfer_run_streams_stdout_and_stderr_with_unicode_filename(self):
        self.path.write_text(
            "import sys\nprint('日本語の出力', flush=True)\n"
            "print('注意', file=sys.stderr, flush=True)\n", encoding="utf-8",
        )
        runner = self.runner()
        run_id = runner.start(self.path, self.target)
        events = collect(runner, run_id)
        runner.shutdown()
        self.assertEqual(events[-1][2][0:2], ("success", 0))
        self.assertTrue(any(item[1] == "started" for item in events))
        stdout = "".join(item[2][1] for item in events if item[1] == "output" and item[2][0] == "stdout")
        stderr = "".join(item[2][1] for item in events if item[1] == "output" and item[2][0] == "stderr")
        self.assertIn("日本語の出力", stdout)
        self.assertIn("注意", stderr)
        uploaded = list(self.remote_base.rglob("program.py"))
        self.assertEqual(len(uploaded), 1)
        self.assertEqual(uploaded[0].read_bytes(), self.path.read_bytes())
        self.assertFalse(runner._thread.is_alive())

    def test_nonzero_exit_is_distinct_from_transfer_failure(self):
        self.path.write_text("import sys\nsys.exit(7)\n", encoding="utf-8")
        runner = self.runner()
        events = collect(runner, runner.start(self.path, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][0:2], ("failed", 7))
        self.sftp.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(1)\n", encoding="utf-8")
        runner = self.runner()
        events = collect(runner, runner.start(self.path, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][0:2], ("failed", None))
        self.assertFalse(any(item[1] == "started" for item in events))

    def test_stop_targets_only_this_remote_program(self):
        self.path.write_text(
            "import time\nprint('ready', flush=True)\n"
            "while True: time.sleep(1)\n", encoding="utf-8",
        )
        unrelated = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        try:
            runner = self.runner()
            run_id = runner.start(self.path, self.target)
            events = []
            while True:
                event = runner.events.get(timeout=8)
                events.append(event)
                if event[:2] == (run_id, "started"):
                    break
            with self.assertRaisesRegex(RuntimeError, "実行中"):
                runner.start(self.path, self.target)
            runner.stop()
            events.extend(collect(runner, run_id))
            runner.shutdown()
            self.assertEqual(events[-1][2][0], "stopped")
            self.assertIsNone(runner._stop_timer)
            self.assertTrue(any(item[1] == "stage" and "停止要求を受信" in item[2] for item in events))
            self.assertFalse(runner._thread.is_alive())
            self.assertIsNone(unrelated.poll())
        finally:
            unrelated.terminate()
            unrelated.wait(timeout=3)

    def test_each_transfer_uses_a_new_remote_directory(self):
        runner = self.runner()
        self.path.write_text("print('first')\n", encoding="utf-8")
        self.assertEqual(collect(runner, runner.start(self.path, self.target))[-1][2][0], "success")
        self.path.write_text("print('second')\n", encoding="utf-8")
        self.assertEqual(collect(runner, runner.start(self.path, self.target))[-1][2][0], "success")
        runner.shutdown()
        contents = sorted(path.read_text(encoding="utf-8") for path in self.remote_base.rglob("program.py"))
        self.assertEqual(contents, ["print('first')\n", "print('second')\n"])

    def test_event_queue_is_bounded(self):
        runner = self.runner()
        for _ in range(1000):
            runner._emit((1, "output", ("stdout", "x" * 1024)))
        runner._emit((1, "done", ("success", 0, "done")))
        self.assertLessEqual(runner.events.qsize(), 256)
        self.assertGreater(runner.dropped_chunks, 0)
        last = None
        while not runner.events.empty():
            last = runner.events.get_nowait()
        self.assertEqual(last[1], "done")

    def test_disconnect_after_start_is_reported_as_unknown(self):
        self.path.write_text("print('hello')\n", encoding="utf-8")
        self.ssh.write_text(
            f"#!{sys.executable}\n"
            "import json, os, shlex, sys\n"
            "command = sys.argv[-1]\n"
            "if 'stop_received' in command:\n"
            "    print(json.dumps({'kind': 'started', 'pid': 123}), flush=True)\n"
            "    sys.exit(255)\n"
            "args = shlex.split(command)\n"
            "os.execv(sys.executable, [sys.executable, *args[1:]])\n",
            encoding="utf-8",
        )
        runner = self.runner()
        events = collect(runner, runner.start(self.path, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][0], "unknown")

    def test_done_without_started_does_not_claim_success(self):
        self.path.write_text("print('hello')\n", encoding="utf-8")
        self.ssh.write_text(
            f"#!{sys.executable}\n"
            "import json, os, shlex, sys\n"
            "command = sys.argv[-1]\n"
            "if 'stop_received' in command:\n"
            "    print(json.dumps({'kind': 'done', 'code': 0, 'stopped': False}), flush=True)\n"
            "    sys.exit(0)\n"
            "args = shlex.split(command)\n"
            "os.execv(sys.executable, [sys.executable, *args[1:]])\n",
            encoding="utf-8",
        )
        runner = self.runner()
        events = collect(runner, runner.start(self.path, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][0], "failed")
        self.assertFalse(any(item[1] == "started" for item in events))

    def test_cancel_during_transfer_never_starts_python(self):
        self.path.write_text("print('should not run')\n", encoding="utf-8")
        self.sftp.write_text(
            f"#!{sys.executable}\nimport time\nwhile True: time.sleep(1)\n",
            encoding="utf-8",
        )
        runner = self.runner()
        run_id = runner.start(self.path, self.target)
        while True:
            event = runner.events.get(timeout=8)
            if event[:2] == (run_id, "stage") and "SFTP" in event[2]:
                break
        runner.stop()
        events = collect(runner, run_id)
        runner.shutdown()
        self.assertEqual(events[-1][2][0], "cancelled")
        self.assertFalse(any(item[1] == "started" for item in events))

    def test_project_run_transfers_selected_tree_and_preserves_existing_files(self):
        project = self.root / "project"
        (project / "lib").mkdir(parents=True)
        (project / "main.py").write_text("from lib.helper import message\nprint(message())\n", encoding="utf-8")
        (project / "lib" / "helper.py").write_text("def message(): return 'project ok'\n", encoding="utf-8")
        (project / "unused.txt").write_text("do not upload", encoding="utf-8")
        self.remote_base.mkdir()
        (self.remote_base / "existing.txt").write_text("keep", encoding="utf-8")
        self.sftp.write_text(
            f"#!{sys.executable}\nimport shlex, shutil, sys\n"
            "for line in sys.stdin.buffer:\n"
            "    parts = shlex.split(line.decode('utf-8'))\n"
            "    assert parts[0] == 'put'\n"
            "    shutil.copyfile(parts[1], parts[2])\n",
            encoding="utf-8",
        )
        plan = build_project_plan(project, project / "main.py", ["main.py", "lib/helper.py"])
        runner = self.runner()
        events = collect(runner, runner.start_project(plan, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][:2], ("success", 0))
        self.assertIn("project ok", "".join(event[2][1] for event in events if event[1] == "output"))
        self.assertEqual((self.remote_base / "existing.txt").read_text(), "keep")
        self.assertEqual(len(list(self.remote_base.rglob("main.py"))), 1)
        self.assertFalse(list(self.remote_base.rglob("unused.txt")))

    def test_project_candidates_exclude_hidden_symlinks_and_require_entrypoint(self):
        project = self.root / "project"
        project.mkdir()
        (project / "main.py").write_text("print('ok')\n", encoding="utf-8")
        (project / ".env").write_text("SECRET=one", encoding="utf-8")
        (project / "link.py").symlink_to(project / "main.py")
        (project / ".git").mkdir()
        (project / ".git" / "config").write_text("private", encoding="utf-8")
        self.assertEqual(available_project_files(project), (Path("main.py"),))
        with self.assertRaises(ValueError):
            build_project_plan(project, "main.py", ["link.py"])
        with self.assertRaises(ValueError):
            build_project_plan(project, "main.py", ["../main.py"])
        with self.assertRaises(ValueError):
            build_project_plan(project, self.path, ["main.py"])

    def test_failed_project_transfer_does_not_start_program(self):
        project = self.root / "project"
        project.mkdir()
        (project / "main.py").write_text("print('must not start')\n", encoding="utf-8")
        (project / "data.txt").write_text("data", encoding="utf-8")
        self.sftp.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(1)\n", encoding="utf-8")
        plan = build_project_plan(project, "main.py", ["main.py", "data.txt"])
        runner = self.runner()
        events = collect(runner, runner.start_project(plan, self.target))
        runner.shutdown()
        self.assertEqual(events[-1][2][:2], ("failed", None))
        self.assertFalse(any(event[1] == "started" for event in events))

    def test_project_transfer_size_limit_applies_to_selected_files(self):
        project = self.root / "project"
        project.mkdir()
        (project / "main.py").write_text("print('ok')\n", encoding="utf-8")
        with (project / "large.bin").open("wb") as file:
            file.truncate(51 * 1024 * 1024)
        self.assertIn(Path("large.bin"), available_project_files(project))
        self.assertEqual(build_project_plan(project, "main.py", ["main.py"]).files, (Path("main.py"),))
        with self.assertRaises(ValueError):
            build_project_plan(project, "main.py", ["main.py", "large.bin"])


class RemoteUiTests(unittest.TestCase):
    def test_project_menu_passes_selected_files_to_pi_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            path = project / "main.py"
            path.write_text("print('ok')\n", encoding="utf-8")
            plan = build_project_plan(project, path, ["main.py"])
            fake = SimpleNamespace(
                mode="pi", project=SimpleNamespace(root=project), path=path,
                dirty=False, run_pi_code=Mock(),
            )
            with patch("circuit_lab.app.ProjectTransferDialog", return_value=SimpleNamespace(result=plan)):
                CircuitLabApp.run_pi_project(fake)
            fake.run_pi_code.assert_called_once_with(project_plan=plan)

    def test_pi_run_saves_changes_before_starting_transfer(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "demo.py"
            path.write_text("print('old')\n", encoding="utf-8")
            target = validate_target("Pi", "pi.local", 22, "maker", "", "/home/maker/CircuitLab")
            order = []
            remote_runner = Mock()
            remote_runner.start.side_effect = lambda *_: order.append("transfer") or 1
            fake = SimpleNamespace(
                mode="pi", active_run_id=None, pi_probe=SimpleNamespace(busy=False),
                _selected_pi_target=lambda: target, remote_uncertain=False, pi_enabled=True,
                path=path, dirty=True, save_file=Mock(side_effect=lambda: order.append("save") or True),
                remote_runner=remote_runner, console=Mock(), console_log_chars=0,
                console_log_lines=0, _write_console=Mock(), run_button=Mock(),
                stop_button=Mock(), target=Mock(), pi_choice=Mock(),
                pi_add_button=Mock(), pi_edit_button=Mock(), pi_delete_button=Mock(),
                pi_check_button=Mock(), pi_disconnect_button=Mock(),
                _set_file_editing_enabled=Mock(), _show_panel=Mock(), _refresh_pi_manager=Mock(),
            )
            CircuitLabApp.run_pi_code(fake)
            self.assertEqual(order, ["save", "transfer"])
            self.assertEqual(fake.active_run_mode, "pi")

    def test_unknown_remote_result_blocks_next_unchecked_run(self):
        events = queue.Queue()
        events.put((3, "done", ("unknown", None, "通信が切れました。")))
        fake = SimpleNamespace(
            remote_runner=SimpleNamespace(events=events, dropped_chunks=0),
            _remote_dropped_seen=0, active_run_id=3, active_run_mode="pi",
            remote_uncertain=False, _write_console=Mock(), run_button=Mock(),
            stop_button=Mock(), target=Mock(), pi_choice=Mock(), pi_add_button=Mock(),
            pi_edit_button=Mock(), pi_delete_button=Mock(), pi_check_button=Mock(),
            pi_disconnect_button=Mock(), pi_targets=["x"], pi_last_verified=None,
            _set_file_editing_enabled=Mock(), pi_switch_var=Mock(), pi_switch=Mock(),
            pi_off_pending=False, _set_pi_state=Mock(), _refresh_pi_manager=Mock(),
        )
        CircuitLabApp._drain_remote_events(fake)
        self.assertTrue(fake.remote_uncertain)
        self.assertIsNone(fake.active_run_id)
        self.assertIn("停止を確認できません", "".join(call.args[0] for call in fake._write_console.call_args_list))

    def test_target_switch_changes_run_button_and_stop_action(self):
        fake = SimpleNamespace(
            mode="pi", pi_panel=Mock(), arduino_panel=Mock(), run_button=Mock(),
            device_menu=Mock(), panel_windows={},
            compile_button=Mock(), upload_button=Mock(), stop_button=Mock(),
            serial_monitor=SimpleNamespace(busy=False), serial_connect_button=Mock(),
            active_run_id=None, pi_request_id=None,
            _update_target_label=Mock(), _refresh_highlight=Mock(), run_pi_code=Mock(),
            run_code=Mock(),
        )
        CircuitLabApp._on_target_changed(fake)
        self.assertEqual(fake.run_button.configure.call_args.kwargs["text"], "Piで実行")
        fake.mode = "python"
        CircuitLabApp._on_target_changed(fake)
        self.assertEqual(fake.run_button.configure.call_args.kwargs["text"], "Python を実行")
        fake = SimpleNamespace(
            serial_upload_pending=False, active_run_mode="pi", remote_runner=Mock(),
            runner=Mock(), arduino_runner=Mock(), _write_console=Mock(), stop_button=Mock(),
        )
        CircuitLabApp.stop_code(fake)
        fake.remote_runner.stop.assert_called_once()
        fake.runner.stop.assert_not_called()
        fake.arduino_runner.stop.assert_not_called()

    def test_unsafe_previous_run_requires_user_confirmation(self):
        fake = SimpleNamespace(mode="pi", active_run_id=None, pi_probe=SimpleNamespace(busy=False),
                               _selected_pi_target=lambda: object(), remote_uncertain=True,
                               pi_enabled=True)
        with patch("circuit_lab.app.messagebox.askyesno", return_value=False) as confirm:
            CircuitLabApp.run_pi_code(fake)
        confirm.assert_called_once()


if __name__ == "__main__":
    unittest.main()
