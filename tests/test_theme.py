import unittest

from circuit_lab.theme import THEMES


class ThemeTests(unittest.TestCase):
    def test_cyberpunk_palette_and_existing_themes(self):
        self.assertEqual(set(THEMES), {"light", "dark", "cyberpunk"})
        expected = {
            "background": "#090E14",
            "sidebar_background": "#101922",
            "editor_background": "#0B121A",
            "accent": "#00E5D0",
            "border": "#24505B",
            "foreground": "#B4C9D3",
            "muted": "#7895A5",
            "keyword": "#E58EDC",
            "warning": "#FF537E",
        }
        for key, color in expected.items():
            self.assertEqual(THEMES["cyberpunk"][key], color)
        self.assertEqual(set(THEMES["light"]), set(THEMES["dark"]))
        self.assertEqual(set(THEMES["dark"]), set(THEMES["cyberpunk"]))


if __name__ == "__main__":
    unittest.main()
