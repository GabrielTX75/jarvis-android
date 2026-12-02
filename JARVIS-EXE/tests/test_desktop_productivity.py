from pathlib import Path
import ast
import unittest

APP = Path(__file__).resolve().parents[1] / "app"


class ProductivityHubTests(unittest.TestCase):
    def test_module_is_valid_python_and_avoids_eval(self):
        source = (APP / "desktop_productivity.py").read_text(encoding="utf-8")
        tree = ast.parse(source, filename="desktop_productivity.py")
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        self.assertFalse(any(isinstance(node.func, ast.Name) and node.func.id == "eval" for node in calls))

    def test_calculator_uses_restricted_arithmetic(self):
        import sys
        sys.path.insert(0, str(APP))
        from desktop_productivity import calculate_expression
        self.assertEqual(calculate_expression("2 + 3 * 4"), 14)
        self.assertEqual(calculate_expression("(10 - 4) / 2"), 3)
        with self.assertRaises(ValueError):
            calculate_expression("__import__('os').system('whoami')")


if __name__ == "__main__":
    unittest.main()
