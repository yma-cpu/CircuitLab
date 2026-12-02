import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from circuit_lab.code_assist import CatalogError, load_standard_catalog
from circuit_lab.user_library import UserLibrary, SECRET_PATTERN, library_path


def fields(category_id="std:basic", name="自分の例"):
    return {
        "name": name, "description": "練習用", "targets": ["python"],
        "language": "python", "kind": "SNIPPET", "category_id": category_id,
        "tags": ["練習"], "code": "print('ok')\n", "required_libraries": [],
        "required_hardware": [], "usage_conditions": "保存してから確認", "verification": "unverified",
        "level": "beginner", "parameters": [],
    }


class UserLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        categories, items = load_standard_catalog()
        self.path = Path(self.temporary.name) / "library" / "user_library.json"
        self.library = UserLibrary(categories, items, self.path).load()

    def test_create_edit_delete_and_standard_read_only(self):
        item_id = self.library.create_item(fields())
        self.assertTrue(item_id.startswith("user:"))
        self.assertEqual(len(self.library.items), len(self.library.standard_items) + 1)
        changed = fields(name="更新した例")
        self.library.edit_item(item_id, changed)
        self.assertEqual(next(item.name for item in self.library.items if item.id == item_id), "更新した例")
        self.library.toggle_favorite(item_id)
        self.assertIn(item_id, self.library.favorites)
        self.library.delete_item(item_id)
        self.assertNotIn(item_id, self.library.favorites)
        with self.assertRaises(CatalogError):
            self.library.edit_item("std:python_print", changed)
        with self.assertRaises(CatalogError):
            self.library.delete_item("std:python_print")

    def test_category_move_and_clone_preserves_standard(self):
        category_id = self.library.create_category("私の分類")
        item_id = self.library.create_item(fields(category_id))
        self.library.rename_category(category_id, "新しい分類")
        self.assertEqual(self.library.categories[category_id], "新しい分類")
        with self.assertRaises(CatalogError):
            self.library.delete_category(category_id)
        self.library.delete_category(category_id, "std:basic")
        self.assertEqual(next(item.category_id for item in self.library.items if item.id == item_id), "std:basic")
        standard = next(item for item in self.library.standard_items if item.id == "std:python_print")
        clone_id = self.library.clone_item(standard)
        clone = next(item for item in self.library.items if item.id == clone_id)
        self.assertEqual(clone.source_id, standard.id)
        self.assertEqual(clone.verification, "unverified")
        self.assertEqual(standard.name, "文字を表示")

    def test_file_is_separate_and_backup_can_restore(self):
        first = self.library.create_item(fields(name="第一版"))
        self.library.create_item(fields(name="第二版"))
        self.assertTrue(self.library.backup_path.is_file())
        self.assertEqual(len(UserLibrary(self.library.standard_categories, self.library.standard_items, self.path).load().data["items"]), 2)
        self.path.write_text("broken", encoding="utf-8")
        with self.assertRaises(CatalogError):
            UserLibrary(self.library.standard_categories, self.library.standard_items, self.path).load()
        recovered = UserLibrary(self.library.standard_categories, self.library.standard_items, self.path)
        self.assertTrue(recovered.backup_available())
        recovered.restore_backup()
        self.assertEqual([row["id"] for row in recovered.data["items"]], [first])
        self.assertTrue(list(self.path.parent.glob("*.corrupt-*")))

    def test_export_import_conflicts_require_decisions(self):
        item_id = self.library.create_item(fields())
        self.library.toggle_favorite(item_id)
        export = Path(self.temporary.name) / "export.json"
        self.library.export_to(export)
        exported = json.loads(export.read_text(encoding="utf-8"))
        self.assertEqual(len(exported["items"]), 1)
        self.assertEqual(exported["items"][0]["id"], item_id)
        self.assertTrue(all(row["id"].startswith("user:") for row in exported["items"]))
        incoming, conflicts = self.library.preview_import(export)
        self.assertEqual(conflicts, (item_id,))
        with self.assertRaises(CatalogError):
            self.library.import_payload(incoming, {})
        self.library.import_payload(incoming, {item_id: "skip"})
        self.assertEqual(len(self.library.data["items"]), 1)
        self.library.import_payload(incoming, {item_id: "duplicate"})
        self.assertEqual(len(self.library.data["items"]), 2)
        self.assertEqual(len(set(row["id"] for row in self.library.data["items"])), 2)

    def test_import_overwrite_and_invalid_data(self):
        item_id = self.library.create_item(fields())
        incoming = copy.deepcopy(self.library.data)
        incoming["items"][0]["name"] = "取込後"
        self.library.import_payload(incoming, {item_id: "overwrite"})
        self.assertEqual(next(row["name"] for row in self.library.data["items"] if row["id"] == item_id), "取込後")
        invalid = copy.deepcopy(incoming)
        invalid["items"][0]["id"] = "std:python_print"
        with self.assertRaises(CatalogError):
            self.library.import_payload(invalid, {})
        future = copy.deepcopy(incoming)
        future["schema_version"] = 2
        with self.assertRaises(CatalogError):
            self.library.import_payload(future, {})

    def test_category_and_item_conflicts_can_be_duplicated_together(self):
        category_id = self.library.create_category("私の分類")
        item_id = self.library.create_item(fields(category_id))
        incoming = copy.deepcopy(self.library.data)
        self.library.import_payload(incoming, {category_id: "duplicate", item_id: "duplicate"})
        self.assertEqual(len(self.library.data["categories"]), 2)
        self.assertEqual(len(self.library.data["items"]), 2)
        copied_category = next(row["id"] for row in self.library.data["categories"] if row["id"] != category_id)
        copied_item = next(row for row in self.library.data["items"] if row["id"] != item_id)
        self.assertEqual(copied_item["category_id"], copied_category)

    def test_export_does_not_overwrite_live_library(self):
        self.library.create_item(fields())
        with self.assertRaises(CatalogError):
            self.library.export_to(self.path)
        with self.assertRaises(CatalogError):
            self.library.export_to(self.library.backup_path)

    def test_linux_library_location_uses_data_directory(self):
        with patch("circuit_lab.user_library.sys.platform", "linux"), \
             patch.dict(os.environ, {"XDG_DATA_HOME": "/tmp/circuitlab-data"}):
            self.assertEqual(library_path(), Path("/tmp/circuitlab-data/CircuitLab/library/user_library.json"))

    def test_external_change_is_not_overwritten(self):
        self.library.create_item(fields())
        self.path.write_text(self.path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with self.assertRaises(CatalogError):
            self.library.create_item(fields(name="二件目"))

    def test_secret_warning_pattern(self):
        self.assertIsNotNone(SECRET_PATTERN.search("password = 'abc'"))
        self.assertIsNotNone(SECRET_PATTERN.search("-----BEGIN PRIVATE KEY-----"))
        self.assertIsNone(SECRET_PATTERN.search("print('hello')"))


if __name__ == "__main__":
    unittest.main()
