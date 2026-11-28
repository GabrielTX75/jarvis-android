import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from api_services import ApiServiceError
from game_vision import build_game_planner


class GameVisionTests(unittest.TestCase):
    @patch("game_vision._request")
    def test_local_planner_uses_only_installed_ollama_model(self, request):
        request.side_effect = [
            {"models": [{"name": "llava:latest"}]},
            {"message": {"content": '{"actions":[],"reason":"aguardando"}'}},
        ]
        planner = build_game_planner(prefer_local=True, local_model="llava:latest", objective="zerar o jogo")
        answer = planner(b"jpeg-frame", 3)
        self.assertIn('"actions":[]', answer)
        self.assertEqual(request.call_count, 2)
        payload = request.call_args.kwargs["payload"]
        self.assertIn("zerar o jogo", payload["messages"][0]["content"])
        self.assertEqual(payload["messages"][0]["images"], ["anBlZy1mcmFtZQ=="])

    @patch("game_vision._request")
    def test_local_planner_fails_if_model_is_not_installed(self, request):
        request.return_value = {"models": [{"name": "llama3.2:3b"}]}
        with self.assertRaises(ApiServiceError):
            build_game_planner(prefer_local=True, local_model="llava:latest")
        self.assertEqual(request.call_count, 1)

    def test_cloud_planner_requires_explicit_gemini_key(self):
        with self.assertRaises(ApiServiceError):
            build_game_planner(prefer_local=False, gemini_key="")


if __name__ == "__main__":
    unittest.main()
