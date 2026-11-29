"""Validated Raspberry Pi SSH destinations; no credentials are stored here."""

import ipaddress
import re
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath


_USER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
_DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


@dataclass(frozen=True)
class PiTarget:
    id: str
    name: str
    host: str
    port: int
    user: str
    key_path: str
    remote_dir: str

    def to_dict(self):
        return asdict(self)


def validate_target(name, host, port, user, key_path, remote_dir, target_id=None):
    if not all(isinstance(value, str) for value in (name, host, user, key_path, remote_dir)):
        raise ValueError("接続先の各項目を文字で入力してください。")
    name = name.strip()
    host = host.strip()
    user = user.strip()
    key_path = key_path.strip()
    remote_dir = remote_dir.strip()
    if not name or len(name) > 60 or any(ord(c) < 32 for c in name):
        raise ValueError("表示名は1～60文字で入力してください。")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (
            len(host) > 253 or not labels
            or (len(labels) == 4 and all(label.isdigit() for label in labels))
            or not all(_DNS_LABEL.fullmatch(label) for label in labels)
        ):
            raise ValueError("ホスト名またはIPアドレスを確認してください。")
    if (
        isinstance(port, bool) or not isinstance(port, (str, int))
        or not re.fullmatch(r"[0-9]{1,5}", str(port))
    ):
        raise ValueError("SSHポートは1～65535の数字で入力してください。")
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("SSHポートは1～65535の数字で入力してください。")
    if not _USER.fullmatch(user) or user.startswith("-") or len(user) > 32:
        raise ValueError("ユーザー名を確認してください。")
    if key_path:
        if any(ord(c) < 32 for c in key_path):
            raise ValueError("秘密鍵の参照先を確認してください。")
        key_path = str(Path(key_path).expanduser())
        if not Path(key_path).is_absolute():
            raise ValueError("秘密鍵は絶対パスで指定してください。")
    if (
        not remote_dir.startswith("/") or len(remote_dir) > 255
        or any(ord(c) < 32 for c in remote_dir)
        or ".." in PurePosixPath(remote_dir).parts
    ):
        raise ValueError("遠隔ディレクトリは / から始まる絶対パスで入力してください。")
    if target_id is None:
        target_id = uuid.uuid4().hex
    if not isinstance(target_id, str) or not re.fullmatch(r"[0-9a-f]{32}", target_id):
        raise ValueError("接続先IDが正しくありません。")
    return PiTarget(target_id, name, host, port, user, key_path, remote_dir)


def targets_from_settings(value):
    if not isinstance(value, list):
        return []
    result = []
    seen = set()
    for item in value[:100]:
        if not isinstance(item, dict):
            continue
        try:
            target = validate_target(
                item["name"], item["host"], item["port"], item["user"],
                item.get("key_path", ""), item["remote_dir"], item["id"],
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if target.id not in seen:
            result.append(target)
            seen.add(target.id)
    return result
