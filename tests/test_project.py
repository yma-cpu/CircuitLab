import tempfile
import unittest
from pathlib import Path

from circuit_lab.project import Project, create_project


class ProjectTests(unittest.TestCase):
    def test_creates_new_project_folder(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            project = create_project(temporary, "  My Project  ")
            self.assertEqual(project.root.name, "My Project")
            self.assertTrue(project.root.is_dir())
            with self.assertRaises(FileExistsError):
                create_project(temporary, "My Project")

    def test_rejects_invalid_project_names(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            for name in ("", ".", "..", "folder/child", "folder\\child"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    create_project(temporary, name)

    def test_lists_folders_before_files_and_ignores_cache(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            root = Path(temporary)
            (root / "z.py").write_text("", encoding="utf-8")
            (root / "A").mkdir()
            (root / "__pycache__").mkdir()
            project = Project(root)
            self.assertEqual([entry.name for entry in project.children()], ["A", "z.py"])

    def test_rejects_directory_outside_project(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            project = Project(temporary)
            with self.assertRaises(ValueError):
                project.children(Path(temporary).parent)


if __name__ == "__main__":
    unittest.main()
