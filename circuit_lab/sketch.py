from pathlib import Path


def file_mode(path):
    """Return the editor mode for a supported source file."""
    suffix = Path(path).suffix.lower()
    return {".py": "python", ".ino": "arduino"}.get(suffix)


def sketch_folder(path):
    """Check Arduino's main-sketch naming rule and return its folder."""
    path = Path(path)
    if path.suffix.lower() != ".ino":
        raise ValueError("Arduino スケッチは .ino ファイルを選んでください。")
    if path.parent.name != path.stem:
        raise ValueError(
            f"スケッチのフォルダ名を {path.stem} にしてください。"
            f"（例: {path.stem}/{path.name}）"
        )
    return path.parent


def sketch_save_path(selected):
    """Put a new main .ino file in a folder with the same name."""
    path = Path(selected)
    if path.suffix.lower() != ".ino":
        raise ValueError("Arduino モードでは .ino ファイルを保存してください。")
    if path.parent.name == path.stem:
        return path
    return path.parent / path.stem / path.name
