import unittest

from circuit_lab.execution import ExecutionManager


class ExecutionManagerTests(unittest.TestCase):
    def test_only_local_python_is_available(self):
        manager = ExecutionManager()
        self.assertEqual(manager.target_id, "local_python")
        with self.assertRaises(ValueError):
            manager.select_target("arduino")
        self.assertEqual(manager.target_id, "local_python")


if __name__ == "__main__":
    unittest.main()
