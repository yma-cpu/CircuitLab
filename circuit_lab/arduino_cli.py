import json
import shutil
import subprocess
from dataclasses import dataclass


class ArduinoCliError(Exception):
    pass


class ArduinoCliUnavailable(ArduinoCliError):
    pass


@dataclass(frozen=True)
class BoardInfo:
    name: str
    fqbn: str


@dataclass(frozen=True)
class PortInfo:
    address: str
    label: str
    protocol: str
    matching_boards: tuple[BoardInfo, ...]


@dataclass(frozen=True)
class CliSnapshot:
    version: str
    ports: tuple[PortInfo, ...]
    boards: tuple[BoardInfo, ...]


def _boards_from_json(items):
    if not isinstance(items, list):
        raise ArduinoCliError("ボード一覧の形式を読み取れません。")
    boards = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        fqbn = item.get("fqbn")
        if isinstance(name, str) and isinstance(fqbn, str) and fqbn:
            boards.append(BoardInfo(name, fqbn))
    return tuple(boards)


def parse_ports(data):
    if isinstance(data, dict):
        items = data.get("detected_ports")
    else:
        items = data
    if not isinstance(items, list):
        raise ArduinoCliError("接続機器一覧の形式を読み取れません。")
    ports = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("port"), dict):
            continue
        port = item["port"]
        address = port.get("address")
        if not isinstance(address, str) or not address:
            continue
        label = port.get("label")
        protocol = port.get("protocol")
        ports.append(PortInfo(
            address,
            label if isinstance(label, str) and label else address,
            protocol if isinstance(protocol, str) else "",
            _boards_from_json(item.get("matching_boards", [])),
        ))
    return tuple(ports)


def parse_boards(data):
    items = data.get("boards") if isinstance(data, dict) else data
    return _boards_from_json(items)


class ArduinoCli:
    def __init__(self, executable=None):
        self.executable = executable

    def _command(self, *arguments, timeout=10):
        try:
            result = subprocess.run(
                [self.executable, *arguments], capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ArduinoCliError("Arduino CLI の応答が時間内に得られませんでした。") from error
        except OSError as error:
            raise ArduinoCliError(f"Arduino CLI を起動できません: {error}") from error
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise ArduinoCliError(f"Arduino CLI の処理に失敗しました: {detail[:300]}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ArduinoCliError("Arduino CLI の JSON を読み取れません。") from error

    def scan(self):
        executable = self.executable or shutil.which("arduino-cli")
        if executable is None:
            raise ArduinoCliUnavailable("Arduino CLI が見つかりません。")
        self.executable = executable
        version_data = self._command("version", "--json", timeout=5)
        if not isinstance(version_data, dict):
            raise ArduinoCliError("Arduino CLI のバージョン情報を読み取れません。")
        version = version_data.get("VersionString") or version_data.get("version")
        if not isinstance(version, str) or not version:
            raise ArduinoCliError("Arduino CLI のバージョン番号を読み取れません。")
        ports = parse_ports(self._command(
            "board", "list", "--json", "--discovery-timeout", "2s", timeout=8,
        ))
        boards = parse_boards(self._command("board", "listall", "--json", timeout=10))
        return CliSnapshot(version, ports, boards)
