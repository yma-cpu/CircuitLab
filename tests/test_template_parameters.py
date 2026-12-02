import copy
import json
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

from circuit_lab.code_assist import CatalogError, insertion_text, load_standard_catalog, render_template, validate_catalog
from circuit_lab.user_library import UserLibrary


def parameter(name, kind, default, minimum=None, maximum=None, choices=None):
    return {"name": name, "label": name, "description": "入力値", "type": kind,
            "default": default, "min": minimum, "max": maximum, "choices": choices or [], "unit": ""}


def fields():
    return {"name": "個人用ひな形", "description": "", "targets": ["python"], "language": "python",
            "kind": "TEMPLATE", "category_id": "std:basic", "tags": [], "code": "print('hello')",
            "required_libraries": [], "required_hardware": [], "usage_conditions": "",
            "verification": "unverified", "level": "beginner", "parameters": []}


class TemplateParameterTests(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(files("circuit_lab").joinpath("data/assist_catalog.json").read_text(encoding="utf-8"))

    def item(self, code, parameters, language="python"):
        data = copy.deepcopy(self.catalog)
        record = next(row for row in data["items"] if row["kind"] == "TEMPLATE" and row["language"] == language)
        record["code"] = code
        record["parameters"] = parameters
        _categories, items = validate_catalog(data)
        return next(row for row in items if row.id == record["id"])

    def test_built_in_parameter_templates_have_safe_defaults(self):
        _categories, items = load_standard_catalog()
        for key, target in (("std:pc_parameter_repeat", "python"),
                            ("std:arduino_parameter_blink", "arduino"),
                            ("std:pi_parameter_led", "pi")):
            with self.subTest(key=key):
                item = next(row for row in items if row.id == key)
                self.assertIn(target, item.targets)
                self.assertTrue(item.parameters)
                code = render_template(item, {row["name"]: row["default"] for row in item.parameters})
                self.assertNotIn("{{", code)
                if item.language == "python":
                    compile(code, key, "exec")

    def test_numeric_boolean_identifier_and_string_replacement(self):
        item = self.item(
            "value = {{COUNT}}\nratio = {{RATIO}}\nflag = {{ENABLED}}\n{{VARIABLE}} = {{MESSAGE}}\n",
            [parameter("COUNT", "integer", "3", 0, 10), parameter("RATIO", "float", "0.5", 0, 1),
             parameter("ENABLED", "boolean", "true"), parameter("VARIABLE", "identifier", "name"),
             parameter("MESSAGE", "string", "hello")],
        )
        output = render_template(item, {"COUNT": "+04", "RATIO": "0.25", "ENABLED": "false",
                                        "VARIABLE": "user_name", "MESSAGE": "quote: \" and \n"})
        self.assertIn("value = 4", output)
        self.assertIn("ratio = 0.25", output)
        self.assertIn("flag = False", output)
        self.assertIn('user_name = "quote: \\" and \\n"', output)
        compile(output, "generated", "exec")
        with self.assertRaises(CatalogError):
            insertion_text(item, "python")

    def test_arduino_string_escape_and_choice(self):
        item = self.item('const char* text = {{TEXT}};\nconst char* mode = {{MODE}};\n',
                         [parameter("TEXT", "string", "hi"),
                          parameter("MODE", "choice", "manual", choices=["manual", "auto"])], "arduino_cpp")
        output = render_template(item, {"TEXT": "日本語\"\\", "MODE": "auto"})
        self.assertIn('\\346\\227\\245', output)
        self.assertIn('\\"', output)
        self.assertIn('"auto"', output)
        with self.assertRaises(CatalogError):
            render_template(item, {"TEXT": "ok", "MODE": "digitalWrite(1,1)"})

    def test_invalid_values_and_definitions(self):
        item = self.item("int value = {{COUNT}};", [parameter("COUNT", "integer", "1", 0, 10)])
        for value in ("-1", "11", "1+2", "2.5", "", "999999999999999999"):
            with self.subTest(value=value), self.assertRaises(CatalogError):
                render_template(item, {"COUNT": value})
        for code, definitions in (
            ("print({{MISSING}})", []),
            ("print({{BAD-NAME}})", [parameter("BAD-NAME", "integer", "1")]),
            ("print({{COUNT}})", [parameter("COUNT", "integer", "1"), parameter("EXTRA", "integer", "2")]),
            ("print({{COUNT}})", [parameter("COUNT", "integer", "1"), parameter("COUNT", "integer", "2")]),
            ("print({{COUNT}})", [parameter("COUNT", "integer", "5", 10, 20)]),
        ):
            with self.subTest(code=code, definitions=definitions), self.assertRaises(CatalogError):
                self.item(code, definitions)
        with self.assertRaises(CatalogError):
            render_template(item, {"COUNT": "1", "EXTRA": "x"})

    def test_user_template_survives_save_clone_and_import(self):
        categories, standard = load_standard_catalog()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "user_library.json"
            library = UserLibrary(categories, standard, path).load()
            record = fields()
            record.update(kind="TEMPLATE", code="print({{MESSAGE}})\n",
                          parameters=[parameter("MESSAGE", "string", "hello")])
            item_id = library.create_item(record)
            reopened = UserLibrary(categories, standard, path).load()
            original = next(item for item in reopened.items if item.id == item_id)
            self.assertEqual(render_template(original, {"MESSAGE": "world"}), 'print("world")\n')
            clone_id = reopened.clone_item(original)
            clone = next(item for item in reopened.items if item.id == clone_id)
            self.assertEqual(clone.parameters, original.parameters)
            exported = Path(folder) / "export.json"
            reopened.export_to(exported)
            incoming, conflicts = reopened.preview_import(exported)
            reopened.import_payload(incoming, {item_id: "skip", clone_id: "skip"})
            self.assertEqual(len(reopened.data["items"]), 2)


if __name__ == "__main__":
    unittest.main()
