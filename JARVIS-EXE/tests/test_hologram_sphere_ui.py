from pathlib import Path
import ast
import unittest


class HologramSphereUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[1] / "app" / "dashboard.py"
        cls.code = source.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.code)

    def test_dashboard_python_syntax(self):
        self.assertIsNotNone(self.tree)

    def test_particle_sphere_is_part_of_real_dashboard(self):
        self.assertIn("Fibonacci-distributed particles", self.code)
        self.assertIn("J.A.R.V.I.S", self.code)
        self.assertIn("self.root.after(90, self.draw_core)", self.code)

    def test_existing_status_and_chat_controls_remain(self):
        for marker in ("self.status", "self.chat", "self.voice_button", "self.entry"):
            self.assertIn(marker, self.code)


if __name__ == "__main__":
    unittest.main()
