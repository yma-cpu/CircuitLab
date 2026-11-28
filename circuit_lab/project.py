from pathlib import Path


IGNORED_NAMES = {".git", "__pycache__"}


def create_project(parent, name):
    name = name.strip()
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("プロジェクト名にはフォルダ名を入力してください。")
    parent = Path(parent).expanduser()
    if not parent.is_dir():
        raise ValueError("保存先のフォルダが見つかりません。")
    path = parent / name
    path.mkdir()
    return Project(path)


class Project:
    def __init__(self, folder):
        self.root = Path(folder).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"フォルダが見つかりません: {self.root}")

    def children(self, folder=None):
        folder = self.root if folder is None else Path(folder)
        if not folder.resolve().is_relative_to(self.root):
            raise ValueError("プロジェクト外のフォルダです。")
        entries = [
            entry for entry in folder.iterdir()
            if entry.name not in IGNORED_NAMES and not entry.is_symlink()
        ]
        return sorted(entries, key=lambda entry: (not entry.is_dir(), entry.name.casefold()))
