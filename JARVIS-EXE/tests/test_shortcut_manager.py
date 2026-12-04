import unittest

from shortcut_manager import ALLOWED_SHORTCUTS, add_shortcut, normalize_shortcuts


class ShortcutManagerTests(unittest.TestCase):
    def test_add_valid_shortcut(self):
        result = add_shortcut([], "Minha conversa", "chat")
        self.assertEqual(result, [{"name": "Minha conversa", "action": "chat"}])

    def test_rejects_unknown_action(self):
        with self.assertRaises(ValueError):
            add_shortcut([], "Terminal", "run_shell")

    def test_rejects_empty_or_long_name(self):
        with self.assertRaises(ValueError):
            add_shortcut([], "   ", "chat")
        with self.assertRaises(ValueError):
            add_shortcut([], "x" * 25, "chat")

    def test_normalize_discards_untrusted_config_values(self):
        values = [
            {"name": "Abrir", "action": "chat"},
            {"name": "Executar comando", "action": "shell"},
            {"name": "   ", "action": "tools"},
            "not a dictionary",
        ]
        self.assertEqual(normalize_shortcuts(values), [{"name": "Abrir", "action": "chat"}])

    def test_deduplicates_and_caps_at_eight(self):
        values = [{"name": f"Atalho {i}", "action": "chat"} for i in range(10)]
        values.append({"name": "Atalho 0", "action": "chat"})
        self.assertEqual(len(normalize_shortcuts(values)), 8)

    def test_available_actions_are_allowlisted(self):
        self.assertEqual(set(ALLOWED_SHORTCUTS), {
            "chat", "listen", "tools", "projects", "settings",
            "drive", "security", "holograms"
        })


if __name__ == "__main__":
    unittest.main()
