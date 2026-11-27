import unittest

from circuit_lab.syntax import python_spans


class PythonSpansTests(unittest.TestCase):
    def test_detects_keywords_strings_and_comments(self):
        spans = python_spans('if True:\n    print("hello")  # greeting\n')
        self.assertIn(("keyword", (1, 0), (1, 2)), spans)
        self.assertIn(("string", (2, 10), (2, 17)), spans)
        self.assertIn(("comment", (2, 20), (2, 30)), spans)

    def test_incomplete_code_can_be_highlighted(self):
        self.assertIn(("keyword", (1, 0), (1, 2)), python_spans('if "unfinished'))


if __name__ == "__main__":
    unittest.main()
