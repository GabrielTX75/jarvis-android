"""Regression checks for the particle UI and its desktop bridge."""
import ast
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


class ParticleUiTests(unittest.TestCase):
    def test_html_has_particle_canvas_and_bottom_input(self):
        html = (APP / "particle_ui.html").read_text(encoding="utf-8")
        self.assertIn('<canvas id="c"', html)
        self.assertIn('id="message"', html)
        self.assertIn("pywebview.api.send_message", html)
        self.assertIn("pywebview.api.toggle_voice", html)
        self.assertIn("window.setMode", html)

    def test_html_does_not_contain_provider_api_key_or_direct_fetch(self):
        html = (APP / "particle_ui.html").read_text(encoding="utf-8").lower()
        self.assertNotIn("api.openai.com", html)
        self.assertNotIn("cole_sua_chave", html)
        self.assertNotIn("authorization", html)
        self.assertNotIn("fetch(", html)

    def test_python_bridge_and_entrypoint_parse(self):
        for name in ("particle_ui.py", "main.py"):
            source = (APP / name).read_text(encoding="utf-8")
            ast.parse(source, filename=name)

    def test_dashboard_routes_speech_without_transcript_confirmation(self):
        source = (APP / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("Send ordinary speech directly to chat", source)
        self.assertIn("self.send()", source)


if __name__ == "__main__":
    unittest.main()
