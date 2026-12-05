import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from whatsapp_hub import WhatsAppHub


class WhatsAppHubTests(unittest.TestCase):
    def test_normalizes_brazilian_local_number(self):
        self.assertEqual(WhatsAppHub.normalize_phone("(81) 99999-1234"), "5581999991234")

    def test_rejects_invalid_phone(self):
        with self.assertRaises(ValueError):
            WhatsAppHub.normalize_phone("12345")

    def test_chat_url_encodes_message(self):
        url = WhatsAppHub.chat_url("81999991234", "Oi, mãe! Tudo bem?")
        self.assertTrue(url.startswith("https://wa.me/5581999991234?text="))
        self.assertEqual(unquote(url.split("text=", 1)[1]), "Oi, mãe! Tudo bem?")

    def test_open_message_requires_nonempty_text(self):
        hub = WhatsAppHub()
        with self.assertRaises(ValueError):
            hub.open_message("81999991234", "   ")

    def test_schedule_and_open_for_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = WhatsAppHub(Path(tmp) / "whatsapp.json")
            when = datetime.now(timezone.utc) + timedelta(hours=1)
            item_id = hub.schedule_reminder("81999991234", "Oi!", when)
            self.assertEqual(len(hub.pending()), 1)
            with patch("webbrowser.open", return_value=True) as open_browser:
                self.assertTrue(hub.open_scheduled(item_id))
            open_browser.assert_called_once()
            self.assertEqual(hub.pending(), [])
            saved = hub._read()[0]
            self.assertEqual(saved["status"], "opened_for_review")

    def test_schedule_requires_timezone_aware_datetime(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = WhatsAppHub(Path(tmp) / "whatsapp.json")
            with self.assertRaises(ValueError):
                hub.schedule_reminder("81999991234", "Oi!", datetime.now() + timedelta(hours=1))

    def test_call_opens_chat_without_sending_or_starting_call(self):
        with patch("webbrowser.open", return_value=True) as open_browser:
            self.assertTrue(WhatsAppHub().open_call("81999991234", video=True))
        url = open_browser.call_args.args[0]
        self.assertEqual(url, "https://wa.me/5581999991234")


if __name__ == "__main__":
    unittest.main()
