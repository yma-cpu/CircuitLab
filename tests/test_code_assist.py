import copy
import json
import subprocess
import sys
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

from circuit_lab.code_assist import (
    CatalogError, insertion_text, load_standard_catalog, render_template, search_items, validate_catalog,
)


class CodeAssistTests(unittest.TestCase):
    def setUp(self):
        raw = files("circuit_lab").joinpath("data/assist_catalog.json").read_text(encoding="utf-8")
        self.data = json.loads(raw)

    def test_standard_catalog_and_search(self):
        categories, items = load_standard_catalog()
        self.assertGreaterEqual(len(items), 50)
        self.assertEqual({item.kind for item in items}, {"COMMAND", "SNIPPET", "TEMPLATE"})
        for target in ("python", "pi", "arduino"):
            for level in ("beginner", "intermediate", "advanced"):
                with self.subTest(target=target, level=level):
                    self.assertGreaterEqual(len(search_items(items, categories, target=target, level=level)), 3)
        self.assertIn("std:python_print", [item.id for item in search_items(items, categories, "PRINT", target="python")])
        self.assertIn("std:pi_info", [item.id for item in search_items(items, categories, "ホスト名", target="pi")])
        self.assertEqual([item.id for item in search_items(items, categories, "delay", target="arduino", kind="COMMAND")],
                         ["std:arduino_delay"])
        self.assertIn("std:pc_countdown", [item.id for item in search_items(items, categories, target="python", category_id="std:time")])

    def test_old_schema_item_without_level_defaults_to_beginner(self):
        categories, items = validate_catalog(self.data)
        self.assertTrue(categories)
        legacy = copy.deepcopy(self.data)
        legacy["items"][0].pop("level")
        _categories, migrated = validate_catalog(legacy)
        self.assertEqual(migrated[0].level, "beginner")
        self.assertEqual(len(items), len(migrated))

    def test_reject_unsupported_version_duplicate_and_broken_reference(self):
        for change in (lambda data: data.update(schema_version=2),
                       lambda data: data["items"].append(copy.deepcopy(data["items"][0])),
                       lambda data: data["items"][0].update(related_ids=["std:missing"])):
            data = copy.deepcopy(self.data)
            change(data)
            with self.subTest(change=change), self.assertRaises(CatalogError):
                validate_catalog(data)

    def test_reject_target_language_and_unavailable_parameters(self):
        for field, value in (("language", "arduino_cpp"), ("targets", ["arduino"]),
                             ("code", "print({{PASSWORD}})"), ("parameters", [{"name": "PASSWORD"}]),
                             ("updated_at", "yesterday"), ("level", "expert")):
            data = copy.deepcopy(self.data)
            record = next(item for item in data["items"] if item["id"] == "std:python_print")
            record[field] = value
            with self.subTest(field=field), self.assertRaises(CatalogError):
                validate_catalog(data)

    def test_insertion_indent_and_target_guard(self):
        _categories, items = load_standard_catalog()
        snippet = next(item for item in items if item.id == "std:python_loop")
        self.assertEqual(insertion_text(snippet, "pi", "    "),
                         "for number in range(3):\n        print(number)\n")
        arduino = next(item for item in items if item.id == "std:arduino_delay")
        with self.assertRaises(CatalogError):
            insertion_text(arduino, "python")
        self.assertEqual(insertion_text(arduino, "arduino"), "delay(1000);")

    def test_python_examples_have_valid_syntax_and_hardware_conditions(self):
        _categories, items = load_standard_catalog()
        for item in items:
            if item.language == "python":
                with self.subTest(item=item.id):
                    code = render_template(item, {parameter["name"]: parameter["default"] for parameter in item.parameters}) if item.parameters else item.code
                    compile(code, item.id, "exec")
            if item.kind == "TEMPLATE" and item.targets in (("pi",), ("arduino",)):
                self.assertTrue(item.required_hardware, item.id)
                self.assertTrue(item.usage_conditions, item.id)

    def test_file_examples_run_in_isolated_folder(self):
        _categories, items = load_standard_catalog()
        by_id = {item.id: item for item in items}
        sequence = (
            "pc_file_note", "pc_file_read", "pc_csv_log", "pc_csv_summary",
            "pc_json_create", "pc_json_read", "pc_budget", "pc_tasks",
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            script = path / "example.py"
            for key in sequence:
                script.write_text(by_id[f"std:{key}"].code, encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, str(script)], cwd=path, capture_output=True,
                    text=True, timeout=5,
                )
                self.assertEqual(result.returncode, 0, f"{key}: {result.stderr}")
            self.assertIn("23.5", (path / "measurements.csv").read_text(encoding="utf-8"))
            self.assertTrue((path / "tasks.json").exists())


if __name__ == "__main__":
    unittest.main()
