import copy
import json
import unittest
from importlib.resources import files

from circuit_lab.code_assist import (
    CatalogError, insertion_text, load_standard_catalog, search_items, validate_catalog,
)


class CodeAssistTests(unittest.TestCase):
    def setUp(self):
        raw = files("circuit_lab").joinpath("data/assist_catalog.json").read_text(encoding="utf-8")
        self.data = json.loads(raw)

    def test_standard_catalog_and_search(self):
        categories, items = load_standard_catalog()
        self.assertEqual(len(items), 5)
        self.assertEqual({item.kind for item in items}, {"COMMAND", "SNIPPET", "TEMPLATE"})
        self.assertEqual([item.id for item in search_items(items, categories, "PRINT", target="python")],
                         ["std:python_print", "std:python_loop"])
        self.assertEqual([item.id for item in search_items(items, categories, "ホスト名", target="pi")],
                         ["std:pi_info"])
        self.assertEqual([item.id for item in search_items(items, categories, "delay", target="arduino", kind="COMMAND")],
                         ["std:arduino_delay"])
        self.assertEqual(search_items(items, categories, target="python", category_id="std:time"), ())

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
                             ("updated_at", "yesterday")):
            data = copy.deepcopy(self.data)
            data["items"][0][field] = value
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


if __name__ == "__main__":
    unittest.main()
