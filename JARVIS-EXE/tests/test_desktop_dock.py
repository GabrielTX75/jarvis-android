from pathlib import Path
import ast
import unittest


APP = Path(__file__).resolve().parents[1] / "app"


class DesktopDockTests(unittest.TestCase):
    def test_dashboard_and_dock_are_valid_python(self):
        for name in ("dashboard.py", "desktop_dock.py"):
            source = (APP / name).read_text(encoding="utf-8")
            ast.parse(source, filename=name)

    def test_dashboard_connects_dock_to_user_commands_and_shutdown(self):
        source = (APP / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("from desktop_dock import DesktopDock", source)
        self.assertIn("DesktopDock(self, APP_DIR / \"daily_briefing_state.json\")", source)
        self.assertIn("self.desktop_dock.on_first_user_call()", source)
        self.assertIn("self.desktop_dock.close()", source)

    def test_dock_keeps_shortcuts_and_tracks_one_briefing_per_local_day(self):
        source = (APP / "desktop_dock.py").read_text(encoding="utf-8")
        for label in ("PROJETOS", "CONTROLE", "SEGURANÇA", "MAPAS", "AGENDA", "NOTÍCIAS", "MÚSICA"):
            self.assertIn(label, source)
        self.assertIn("last_briefing_date", source)
        self.assertIn("datetime.now().date().isoformat()", source)
        self.assertIn("RECOLHER PAINÉIS", source)


if __name__ == "__main__":
    unittest.main()
