"""Explicit, bounded file list for a Raspberry Pi project run."""

import os
from dataclasses import dataclass
from pathlib import Path


EXCLUDED_NAMES = {".git", ".circuitlab", "__pycache__", ".venv", "venv", ".env"}
MAX_FILES = 500
MAX_BYTES = 50 * 1024 * 1024
MAX_CANDIDATES = 2000


@dataclass(frozen=True)
class RemoteProjectPlan:
    root: Path
    entrypoint: Path  # relative to root
    files: tuple[Path, ...]  # relative to root
    total_bytes: int


def available_project_files(root):
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("プロジェクトフォルダが見つかりません。")
    found = []
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            name for name in dirs
            if not name.startswith(".") and name not in EXCLUDED_NAMES
            and not (Path(folder) / name).is_symlink()
        )
        for name in sorted(names):
            path = Path(folder) / name
            if name.startswith(".") or name in EXCLUDED_NAMES or path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root)
            if any(ord(char) < 32 or ord(char) == 127 for char in relative.as_posix()):
                continue
            found.append(relative)
            if len(found) > MAX_CANDIDATES:
                raise ValueError("転送候補が多すぎます（最大2,000件）。対象フォルダを整理してください。")
    return tuple(found)


def build_project_plan(root, entrypoint, selected):
    root = Path(root).expanduser().resolve()
    entrypoint = Path(entrypoint)
    if entrypoint.is_absolute():
        try:
            entrypoint = entrypoint.resolve().relative_to(root)
        except ValueError as error:
            raise ValueError("実行ファイルがプロジェクトの外にあります。") from error
    candidates = set(available_project_files(root))
    if entrypoint.suffix.lower() != ".py" or entrypoint not in candidates:
        raise ValueError("実行するPythonファイルが転送対象にありません。")
    files = tuple(dict.fromkeys(Path(item) for item in selected))
    if not files or entrypoint not in files or any(item not in candidates for item in files):
        raise ValueError("転送ファイル一覧が正しくありません。実行ファイルを含めて選び直してください。")
    total = sum((root / item).stat().st_size for item in files)
    if len(files) > MAX_FILES or total > MAX_BYTES:
        raise ValueError("一回の転送は最大500件・合計50MiBです。ファイルを選び直してください。")
    return RemoteProjectPlan(root, entrypoint, files, total)
