import tempfile
import unittest
from pathlib import Path

from circuit_lab.settings import DEFAULT_SETTINGS, load_settings, save_settings


class SettingsTests(unittest.TestCase):
    def test_new_settings_use_dark_theme(self):
        self.assertEqual(DEFAULT_SETTINGS["theme"], "dark")

    def test_round_trip(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            path = Path(temporary) / "nested" / "settings.json"
            expected = {"theme": "dark", "last_project": "/example"}
            save_settings(expected, path)
            self.assertEqual(load_settings(path), expected)

    def test_cyberpunk_theme_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            expected = {"theme": "cyberpunk", "last_project": None}
            save_settings(expected, path)
            self.assertEqual(load_settings(path), expected)

    def test_invalid_file_uses_defaults(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            path = Path(temporary) / "settings.json"
            path.write_text("{bad json", encoding="utf-8")
            self.assertEqual(load_settings(path), DEFAULT_SETTINGS)
            path.write_text('{"theme": "unknown", "last_project": 12}', encoding="utf-8")
            self.assertEqual(load_settings(path), DEFAULT_SETTINGS)


if __name__ == "__main__":
    unittest.main()
