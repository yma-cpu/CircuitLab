import json
import os
import sys
import tempfile
from pathlib import Path

from circuit_lab.panel_layout import normalize_panel_layout
from circuit_lab.pi_targets import targets_from_settings


DEFAULT_SETTINGS = {"theme": "dark", "last_project": None}


def settings_path():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "CircuitLab" / "settings.json"


def load_settings(path=None):
    path = settings_path() if path is None else Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return DEFAULT_SETTINGS.copy()
    if not isinstance(data, dict):
        return DEFAULT_SETTINGS.copy()
    theme = data.get("theme")
    last_project = data.get("last_project")
    result = {
        "theme": theme if theme in ("light", "dark", "cyberpunk") else "dark",
        "last_project": last_project if isinstance(last_project, str) else None,
    }
    if "panels" in data:
        result["panels"] = normalize_panel_layout(data["panels"])
    if "pi_targets" in data:
        result["pi_targets"] = [target.to_dict() for target in targets_from_settings(data["pi_targets"])]
    return result


def save_settings(settings, path=None):
    path = settings_path() if path is None else Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".settings-",
            suffix=".json", delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(settings, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
