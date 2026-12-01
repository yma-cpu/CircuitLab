import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from circuit_lab.app import CircuitLabApp
from tools.measure_asus import measure, parse_stat, read_sample


def write_proc(root, ticks, rss):
    folder = root / "1234"
    folder.mkdir(exist_ok=True)
    fields = ["S"] + ["0"] * 19
    fields[11] = str(ticks)
    fields[12] = "0"
    fields[19] = "777"
    (folder / "stat").write_text("1234 (Circuit Lab) " + " ".join(fields), encoding="ascii")
    (folder / "status").write_text(f"Name:\tpython3\nVmRSS:\t{rss} kB\n", encoding="ascii")


class StabilityTests(unittest.TestCase):
    def test_idle_polling_slowers_without_delaying_active_work(self):
        fake = SimpleNamespace(
            active_run_id=None, serial_monitor=SimpleNamespace(busy=False),
            arduino_busy=False, serial_upload_pending=False,
            pi_request_id=None, pi_tool_runner=SimpleNamespace(busy=False),
        )
        self.assertEqual(CircuitLabApp._event_poll_delay(fake), 250)
        fake.pi_tool_runner.busy = True
        self.assertEqual(CircuitLabApp._event_poll_delay(fake), 50)
        fake.pi_tool_runner.busy = False
        fake.active_run_id = 3
        self.assertEqual(CircuitLabApp._event_poll_delay(fake), 50)

    def test_linux_proc_parser_and_interval_cpu(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_proc(root, 100, 50392)
            self.assertEqual(read_sample(1234, root), (100, 777, 50392))
            self.assertEqual(parse_stat("1234 (name with ) text) " +
                                        (root / "1234" / "stat").read_text().split(") ", 1)[1]), (100, 777))
            times = iter((10.0, 20.0))
            def advance(_seconds):
                write_proc(root, 200, 51000)
            before, after, cpu, elapsed = measure(
                1234, 10, root, sleep=advance, clock=lambda: next(times),
            )
            self.assertEqual((before, after, elapsed), (50392, 51000, 10.0))
            self.assertAlmostEqual(cpu, 100 / os.sysconf("SC_CLK_TCK") / 10 * 100)


if __name__ == "__main__":
    unittest.main()
