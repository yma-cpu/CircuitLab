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
    def test_asus_uno_output_with_no_installed_board_list(self):
        board_list = '''{
          "detected_ports": [{
            "matching_boards": [{"name": "Arduino Uno", "fqbn": "arduino:avr:uno"}],
            "port": {
              "address": "/dev/ttyACM0",
              "label": "/dev/ttyACM0",
              "protocol": "serial",
              "protocol_label": "Serial Port (USB)"
            }
          }]
        }'''
        responses = [
            completed('{"VersionString":"1.6.3"}'),
            completed(board_list),
            completed('{"boards":null}'),
        ]
        with patch("circuit_lab.arduino_cli.subprocess.run", side_effect=responses):
            snapshot = ArduinoCli("arduino-cli").scan()
        self.assertEqual(snapshot.ports[0].address, "/dev/ttyACM0")
        self.assertEqual(
            snapshot.ports[0].matching_boards,
            (BoardInfo("Arduino Uno", "arduino:avr:uno"),),
        )
        self.assertEqual(snapshot.boards, ())
        self.assertEqual(snapshot.warnings, ())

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
        self.assertEqual(parse_ports({"detected_ports": None}), ())
        self.assertEqual(parse_boards({"boards": None}), ())
        self.assertEqual(parse_boards({}), ())
        ports = parse_ports({"detected_ports": [
            {"port": {"address": "/dev/ttyUSB0"}},
            {"port": {"address": "/dev/ttyACM0"}, "matching_boards": []},
        ]})
        self.assertEqual([port.address for port in ports], ["/dev/ttyUSB0", "/dev/ttyACM0"])
        self.assertEqual(ports[0].matching_boards, ())

    def test_legacy_array_with_multiple_devices(self):
        ports = parse_ports([
            {"address": "/dev/ttyUSB0", "boards": []},
            {"address": "/dev/ttyACM0", "boards": [
                {"name": "Arduino Uno", "fqbn": "arduino:avr:uno"},
            ]},
        ])
        self.assertEqual([port.address for port in ports], ["/dev/ttyUSB0", "/dev/ttyACM0"])
        self.assertEqual(ports[1].matching_boards[0].fqbn, "arduino:avr:uno")

    def test_rejects_unexpected_json_structure(self):
        with self.assertRaises(ArduinoCliError):
            parse_ports({"other": []})
        with self.assertRaises(ArduinoCliError):
            parse_boards({"boards": {}})
        with self.assertRaisesRegex(ArduinoCliError, "matching_boards"):
            parse_ports({"detected_ports": [{
                "port": {"address": "/dev/ttyACM0"}, "matching_boards": {},
            }]})

    def test_listall_error_keeps_detected_port(self):
        responses = [
            completed('{"VersionString":"1.6.3"}'),
            completed('{"detected_ports":[{"port":{"address":"/dev/ttyACM0"},"matching_boards":[{"name":"Arduino Uno","fqbn":"arduino:avr:uno"}]}]}'),
            completed('{"boards":{}}'),
        ]
        with patch("circuit_lab.arduino_cli.subprocess.run", side_effect=responses):
            snapshot = ArduinoCli("arduino-cli").scan()
        self.assertEqual(snapshot.ports[0].address, "/dev/ttyACM0")
        self.assertEqual(snapshot.boards, ())
        self.assertIn("boards は配列", snapshot.warnings[0])

    def test_reports_timeout_and_invalid_json(self):
        with patch("circuit_lab.arduino_cli.subprocess.run", side_effect=subprocess.TimeoutExpired("cli", 1)):
            with self.assertRaises(ArduinoCliError):
                ArduinoCli("cli").scan()
        with patch("circuit_lab.arduino_cli.subprocess.run", return_value=completed("not json")):
            with self.assertRaisesRegex(ArduinoCliError, "version --json.*行 1、列 1"):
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
