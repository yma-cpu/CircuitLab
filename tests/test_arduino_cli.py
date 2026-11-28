import subprocess
import unittest
from unittest.mock import patch

from circuit_lab.arduino_cli import (
    ArduinoCli, ArduinoCliError, ArduinoCliUnavailable, BoardInfo,
    parse_boards, parse_ports,
)


def completed(stdout, returncode=0, stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class ArduinoCliTests(unittest.TestCase):
    def test_missing_cli_does_not_run_a_command(self):
        with patch("circuit_lab.arduino_cli.shutil.which", return_value=None):
            with patch("circuit_lab.arduino_cli.subprocess.run") as run:
                with self.assertRaises(ArduinoCliUnavailable):
                    ArduinoCli().scan()
                run.assert_not_called()

    def test_scan_uses_json_commands_without_shell(self):
        responses = [
            completed('{"VersionString":"1.6.3"}'),
            completed('{"detected_ports":[{"port":{"address":"/dev/ttyACM0","label":"USB Port","protocol":"serial"},"matching_boards":[{"name":"Uno","fqbn":"arduino:avr:uno"}]}]}'),
            completed('{"boards":[{"name":"Uno","fqbn":"arduino:avr:uno"}]}'),
        ]
        with patch("circuit_lab.arduino_cli.subprocess.run", side_effect=responses) as run:
            snapshot = ArduinoCli("/example/arduino-cli").scan()
        self.assertEqual(snapshot.version, "1.6.3")
        self.assertEqual(snapshot.ports[0].address, "/dev/ttyACM0")
        self.assertEqual(snapshot.ports[0].matching_boards, (BoardInfo("Uno", "arduino:avr:uno"),))
        self.assertEqual(snapshot.boards, (BoardInfo("Uno", "arduino:avr:uno"),))
        self.assertEqual(run.call_args_list[1].args[0], [
            "/example/arduino-cli", "board", "list", "--json", "--discovery-timeout", "2s",
        ])
        self.assertTrue(all("shell" not in call.kwargs for call in run.call_args_list))

    def test_empty_and_unknown_ports(self):
        self.assertEqual(parse_ports({"detected_ports": []}), ())
        ports = parse_ports({"detected_ports": [
            {"port": {"address": "/dev/ttyUSB0"}},
            {"port": {"address": "/dev/ttyACM0"}, "matching_boards": []},
        ]})
        self.assertEqual([port.address for port in ports], ["/dev/ttyUSB0", "/dev/ttyACM0"])
        self.assertEqual(ports[0].matching_boards, ())

    def test_rejects_unexpected_json_structure(self):
        with self.assertRaises(ArduinoCliError):
            parse_ports({"other": []})
        with self.assertRaises(ArduinoCliError):
            parse_boards({"boards": {}})

    def test_reports_timeout_and_invalid_json(self):
        with patch("circuit_lab.arduino_cli.subprocess.run", side_effect=subprocess.TimeoutExpired("cli", 1)):
            with self.assertRaises(ArduinoCliError):
                ArduinoCli("cli").scan()
        with patch("circuit_lab.arduino_cli.subprocess.run", return_value=completed("not json")):
            with self.assertRaises(ArduinoCliError):
                ArduinoCli("cli").scan()

    def test_reports_cli_command_failure(self):
        with patch(
            "circuit_lab.arduino_cli.subprocess.run",
            return_value=completed("", returncode=1, stderr="device discovery failed"),
        ):
            with self.assertRaisesRegex(ArduinoCliError, "device discovery failed"):
                ArduinoCli("cli").scan()


if __name__ == "__main__":
    unittest.main()
