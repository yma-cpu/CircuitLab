"""Cross-version data and failure-path checks for the 0.4.12 release."""

import copy
import json
import os
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from circuit_lab.code_assist import CatalogError, MAX_CATALOG_BYTES, load_standard_catalog, render_template, search_items
from circuit_lab.pi_targets import targets_from_settings, validate_target
from circuit_lab.settings import load_settings, save_settings
from circuit_lab.user_library import EDITABLE_FIELDS, UserLibrary


class ReleaseDataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.categories, self.standard_items = load_standard_catalog()
        self.path = self.root / "data" / "user_library.json"
        self.library = UserLibrary(self.categories, self.standard_items, self.path).load()

    def _base_record(self):
        record = asdict(next(item for item in self.standard_items if item.id == "std:python_print"))
        record.update(id="user:xlegacy001", name="古い自分のコード", source_id=None, parameters=[])
        return json.loads(json.dumps(record))

    def test_old_settings_and_user_items_survive_new_template_save(self):
        target = validate_target("作業用Pi", "pi.local", 22, "maker", "", "/home/maker/CircuitLab")
        settings_path = self.root / "config" / "settings.json"
        save_settings({"theme": "dark", "last_project": "/tmp/project",
                       "pi_targets": [target.to_dict()],
                       "panels": {"height": 330, "collapsed": False, "console": {"font_size": 14}}}, settings_path)
        previous_settings = settings_path.read_bytes()
        legacy = self._base_record()
        legacy.pop("level")
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"schema_version": 1, "categories": [], "items": [legacy],
                                         "favorites": [legacy["id"]]}, ensure_ascii=False), encoding="utf-8")

        library = UserLibrary(self.categories, self.standard_items, self.path).load()
        old = next(item for item in library.items if item.id == legacy["id"])
        self.assertEqual(old.level, "beginner")
        fields = {key: copy.deepcopy(getattr(old, key)) for key in EDITABLE_FIELDS}
        fields = json.loads(json.dumps(fields))
        fields.update(name="新しいひな形", kind="TEMPLATE", code="print({{MESSAGE}})\n",
                      parameters=[{"name": "MESSAGE", "label": "表示文", "description": "", "type": "string",
                                   "default": "こんにちは", "min": None, "max": None, "choices": [], "unit": ""}])
        new_id = library.create_item(fields)
        reopened = UserLibrary(self.categories, self.standard_items, self.path).load()
        new = next(item for item in reopened.items if item.id == new_id)
        self.assertEqual(render_template(new, {"MESSAGE": "確認"}), 'print("\\u78ba\\u8a8d")\n')
        self.assertIn(legacy["id"], reopened.favorites)
        self.assertEqual(settings_path.read_bytes(), previous_settings)
        settings = load_settings(settings_path)
        self.assertEqual(targets_from_settings(settings["pi_targets"]), [target])
        self.assertEqual(settings["panels"]["height"], 180)
        self.assertEqual(settings["panels"]["console"]["font_size"], 14)

    def test_bad_import_and_oversized_file_leave_current_library_intact(self):
        record = self._base_record()
        self.library.create_item({key: record[key] for key in EDITABLE_FIELDS})
        original_file = self.path.read_bytes()
        original_data = copy.deepcopy(self.library.data)
        broken = self.root / "broken.json"
        for mutation in (
            lambda data: data.update(schema_version=99),
            lambda data: data["items"][0].update(category_id="user:xmissing"),
            lambda data: data["items"][0].update(parameters=[{"name": "MISSING"}]),
        ):
            incoming = copy.deepcopy(original_data)
            mutation(incoming)
            broken.write_text(json.dumps(incoming), encoding="utf-8")
            with self.subTest(mutation=mutation), self.assertRaises(CatalogError):
                self.library.preview_import(broken)
            self.assertEqual(self.path.read_bytes(), original_file)
            self.assertEqual(self.library.data, original_data)
        broken.write_bytes(b" " * (MAX_CATALOG_BYTES + 1))
        with self.assertRaises(CatalogError):
            self.library.preview_import(broken)
        self.assertEqual(self.path.read_bytes(), original_file)

    def test_large_library_and_size_limit_keep_previous_file(self):
        first = self._base_record()
        first["level"] = "beginner"
        initial_fields = {key: first[key] for key in EDITABLE_FIELDS}
        self.library.create_item(initial_fields)
        baseline = copy.deepcopy(self.library.data)
        record = copy.deepcopy(baseline["items"][0])
        incoming = {"schema_version": 1, "categories": [], "items": [], "favorites": []}
        for number in range(200):
            row = copy.deepcopy(record)
            row.update(id=f"user:xbulk{number:04d}", name=f"bulk {number}")
            incoming["items"].append(row)
        self.library.import_payload(incoming, {})
        reopened = UserLibrary(self.categories, self.standard_items, self.path).load()
        self.assertEqual(len(search_items(reopened.items, reopened.categories, "bulk")), 200)
        before = self.path.read_bytes()
        before_data = copy.deepcopy(reopened.data)

        too_large = copy.deepcopy(incoming)
        too_large["items"] = []
        for number in range(26):
            row = copy.deepcopy(record)
            row.update(id=f"user:xhuge{number:04d}", code="x" * 20_000)
            too_large["items"].append(row)
        with self.assertRaises(CatalogError):
            reopened.import_payload(too_large, {})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(reopened.data, before_data)

    def test_failed_replace_preserves_saved_and_in_memory_versions(self):
        record = self._base_record()
        record["level"] = "beginner"
        fields = {key: record[key] for key in EDITABLE_FIELDS}
        item_id = self.library.create_item(fields)
        before_file = self.path.read_bytes()
        before_data = copy.deepcopy(self.library.data)
        replace = os.replace

        def fail_main(source, destination):
            if Path(destination) == self.path:
                raise OSError("simulated write failure")
            return replace(source, destination)

        changed = copy.deepcopy(fields)
        changed["name"] = "保存失敗後の名前"
        with patch("circuit_lab.user_library.os.replace", side_effect=fail_main), self.assertRaises(OSError):
            self.library.edit_item(item_id, changed)
        self.assertEqual(self.path.read_bytes(), before_file)
        self.assertEqual(self.library.data, before_data)
        self.assertTrue(self.library.backup_available())
        self.library.edit_item(item_id, changed)
        self.assertEqual(next(item.name for item in self.library.items if item.id == item_id), "保存失敗後の名前")


if __name__ == "__main__":
    unittest.main()
