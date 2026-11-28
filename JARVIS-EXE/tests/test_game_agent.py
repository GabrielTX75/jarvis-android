import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from game_agent import GameAgentError, parse_action_plan, execute_actions


class GameAgentTests(unittest.TestCase):
    def test_parses_bounded_action_plan(self):
        plan = parse_action_plan('{"reason":"coletar madeira","done":false,"actions":[{"type":"press","key":"w","seconds":0.5},{"type":"click","x":0.5,"y":0.4,"button":"left"}]}')
        self.assertEqual(len(plan["actions"]), 2)
        self.assertEqual(plan["actions"][0]["key"], "w")

    def test_rejects_unknown_key(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"actions":[{"type":"press","key":"delete","seconds":0.2}]}')

    def test_rejects_long_hold(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"actions":[{"type":"press","key":"w","seconds":20}]}')

    def test_rejects_out_of_bounds_click(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"actions":[{"type":"click","x":1.5,"y":0.2}]}')

    def test_rejects_unapproved_action_fields(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"actions":[{"type":"press","key":"w","seconds":0.2,"command":"not allowed"}]}')

    def test_rejects_non_boolean_done_flag(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"done":"yes","actions":[]}')

    def test_rejects_unknown_action_type(self):
        with self.assertRaises(GameAgentError):
            parse_action_plan('{"actions":[{"type":"shell","command":"x"}]}')

    def test_rejects_too_many_actions(self):
        raw = '{"actions":[' + ",".join('{"type":"wait","seconds":0}' for _ in range(7)) + ']}'
        with self.assertRaises(GameAgentError):
            parse_action_plan(raw)

    def test_parses_mouse_hold_and_scroll(self):
        plan = parse_action_plan('{"actions":[{"type":"hold_mouse","button":"left","seconds":0.4},{"type":"scroll","amount":2}]}')
        self.assertEqual(plan["actions"][0]["type"], "hold_mouse")
        self.assertEqual(plan["actions"][1]["amount"], 2)

    def test_execute_actions_uses_normalized_coordinates(self):
        controller = Mock()
        execute_actions([{"type":"click","x":0.5,"y":0.25,"button":"left"}], (1000, 800), controller)
        controller.click.assert_called_once_with(x=500, y=200, button="left", clicks=1, interval=0.1)

    def test_execute_actions_releases_mouse_after_hold(self):
        controller = Mock()
        execute_actions([{"type":"hold_mouse","button":"left","seconds":0.05}], (100, 100), controller)
        controller.mouseDown.assert_called_once_with(button="left")
        controller.mouseUp.assert_called_once_with(button="left")

    def test_execute_actions_releases_key_after_hold(self):
        controller = Mock()
        execute_actions([{"type":"press","key":"w","seconds":0.05}], (100, 100), controller)
        controller.keyDown.assert_called_once_with("w")
        controller.keyUp.assert_called_once_with("w")


if __name__ == "__main__":
    unittest.main()
