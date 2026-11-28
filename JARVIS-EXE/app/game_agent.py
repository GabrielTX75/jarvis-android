"""Bounded, interruptible game-control loop for JARVIS EXE.

This is an experimental single-player/authorized-session controller, not a
universal pro-player guarantee. It never bypasses anti-cheat or automates
competitive/multiplayer services.
"""
import json
import re
import threading
import time

try:
    import pyautogui
except Exception:
    pyautogui = None


ALLOWED_KEYS = {
    "w", "a", "s", "d", "space", "shift", "ctrl", "alt", "e", "q",
    "f", "r", "t", "g", "h", "y", "u", "o", "p", "n",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "enter", "esc", "tab", "up", "down", "left", "right",
    "i", "j", "k", "l", "c", "x", "z", "v", "b", "m",
    "backspace", "home", "end", "pageup", "pagedown", "insert",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"
}
MAX_ACTIONS_PER_FRAME = 6
MAX_STEPS_PER_SESSION = 120
MAX_HOLD_SECONDS = 1.5


class GameAgentError(RuntimeError):
    pass


def game_control_available():
    return pyautogui is not None


def _extract_json(raw):
    text = str(raw or "").strip()
    text = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise GameAgentError("A IA não retornou um plano JSON válido.")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        raise GameAgentError("O plano da IA veio com JSON inválido.") from None


def parse_action_plan(raw):
    """Validate a small, bounded action plan produced by a vision model."""
    data = _extract_json(raw)
    if not isinstance(data, dict) or set(data) - {"actions", "reason", "done"}:
        raise GameAgentError("O plano contém campos não permitidos.")
    if "done" in data and not isinstance(data["done"], bool):
        raise GameAgentError("O indicador de conclusão precisa ser booleano.")
    actions = data.get("actions")
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS_PER_FRAME:
        raise GameAgentError("Quantidade de ações inválida.")
    clean = []
    for item in actions:
        if not isinstance(item, dict):
            raise GameAgentError("Ação inválida.")
        kind = item.get("type")
        if kind == "press":
            if set(item) - {"type", "key", "seconds"}:
                raise GameAgentError("A ação de tecla contém campos não permitidos.")
            key = str(item.get("key", "")).lower()
            duration = float(item.get("seconds", 0.2))
            if key not in ALLOWED_KEYS or not 0.05 <= duration <= MAX_HOLD_SECONDS:
                raise GameAgentError("Tecla ou duração fora dos limites.")
            clean.append({"type": kind, "key": key, "seconds": duration})
        elif kind == "click":
            if set(item) - {"type", "x", "y", "button"}:
                raise GameAgentError("A ação de clique contém campos não permitidos.")
            x, y = float(item.get("x", -1)), float(item.get("y", -1))
            button = str(item.get("button", "left")).lower()
            if not (0 <= x <= 1 and 0 <= y <= 1) or button not in {"left", "right"}:
                raise GameAgentError("Coordenadas ou botão inválidos.")
            clean.append({"type": kind, "x": x, "y": y, "button": button})
        elif kind == "move":
            if set(item) - {"type", "x", "y"}:
                raise GameAgentError("A ação de movimento contém campos não permitidos.")
            x, y = float(item.get("x", -1)), float(item.get("y", -1))
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise GameAgentError("Coordenadas inválidas.")
            clean.append({"type": kind, "x": x, "y": y})
        elif kind == "hold_mouse":
            if set(item) - {"type", "button", "seconds"}:
                raise GameAgentError("A ação de mouse contém campos não permitidos.")
            button = str(item.get("button", "left")).lower()
            duration = float(item.get("seconds", 0.2))
            if button not in {"left", "right"} or not 0.05 <= duration <= MAX_HOLD_SECONDS:
                raise GameAgentError("Botão ou duração do mouse fora dos limites.")
            clean.append({"type": kind, "button": button, "seconds": duration})
        elif kind == "scroll":
            if set(item) - {"type", "amount"}:
                raise GameAgentError("A ação de rolagem contém campos não permitidos.")
            amount = int(item.get("amount", 0))
            if not -5 <= amount <= 5 or amount == 0:
                raise GameAgentError("Rolagem fora dos limites.")
            clean.append({"type": kind, "amount": amount})
        elif kind == "wait":
            if set(item) - {"type", "seconds"}:
                raise GameAgentError("A espera contém campos não permitidos.")
            duration = float(item.get("seconds", 0.2))
            if not 0 <= duration <= 1.5:
                raise GameAgentError("Espera fora dos limites.")
            clean.append({"type": kind, "seconds": duration})
        elif kind == "stop":
            if set(item) != {"type"}:
                raise GameAgentError("A parada contém campos não permitidos.")
            clean.append({"type": kind})
        else:
            raise GameAgentError("Tipo de ação não permitido.")
    return {
        "actions": clean,
        "reason": str(data.get("reason", ""))[:300],
        "done": bool(data.get("done", False)),
    }


def capture_frame_jpeg(max_width=1280, quality=65):
    """Capture the visible desktop only when explicitly requested by the user."""
    if pyautogui is None:
        raise GameAgentError("pyautogui não está instalado.")
    try:
        from PIL import Image
        shot = pyautogui.screenshot()
        screen_size = shot.size
        if shot.width > max_width:
            height = max(1, int(shot.height * max_width / shot.width))
            shot = shot.resize((max_width, height), Image.Resampling.LANCZOS)
        import io
        output = io.BytesIO()
        shot.convert("RGB").save(output, format="JPEG", quality=quality, optimize=True)
        return output.getvalue(), screen_size
    except Exception as exc:
        raise GameAgentError("Não foi possível capturar a tela: " + type(exc).__name__) from None


def execute_actions(actions, screen_size, controller=None, stop_event=None):
    """Execute only validated foreground inputs and always release held keys."""
    controller = controller or pyautogui
    if controller is None:
        raise GameAgentError("Controle de teclado/mouse indisponível.")
    width, height = screen_size
    pressed = set()
    mouse_pressed = set()
    try:
        for action in actions:
            if stop_event is not None and stop_event.is_set():
                break
            kind = action["type"]
            if kind == "stop":
                break
            if kind == "press":
                key = action["key"]
                controller.keyDown(key)
                pressed.add(key)
                deadline = time.monotonic() + action["seconds"]
                while time.monotonic() < deadline:
                    if stop_event is not None and stop_event.is_set():
                        break
                    time.sleep(0.025)
                controller.keyUp(key)
                pressed.discard(key)
            elif kind == "move":
                controller.moveTo(int(action["x"] * width), int(action["y"] * height), duration=0.12)
            elif kind == "click":
                controller.click(
                    x=int(action["x"] * width), y=int(action["y"] * height),
                    button=action["button"], clicks=1, interval=0.1
                )
            elif kind == "hold_mouse":
                button = action["button"]
                controller.mouseDown(button=button)
                mouse_pressed.add(button)
                deadline = time.monotonic() + action["seconds"]
                while time.monotonic() < deadline:
                    if stop_event is not None and stop_event.is_set():
                        break
                    time.sleep(0.025)
                controller.mouseUp(button=button)
                mouse_pressed.discard(button)
            elif kind == "scroll":
                controller.scroll(action["amount"])
            elif kind == "wait":
                deadline = time.monotonic() + action["seconds"]
                while time.monotonic() < deadline:
                    if stop_event is not None and stop_event.is_set():
                        break
                    time.sleep(0.025)
    finally:
        for key in tuple(pressed):
            try:
                controller.keyUp(key)
            except Exception:
                pass
        for button in tuple(mouse_pressed):
            try:
                controller.mouseUp(button=button)
            except Exception:
                pass


class GameAgent:
    """Runs a vision/planning callback in a visible, interruptible control loop."""

    def __init__(self, capture=capture_frame_jpeg, planner=None, controller=None,
                 on_status=None, interval=1.0, max_steps=MAX_STEPS_PER_SESSION):
        self.capture = capture
        self.planner = planner
        self.controller = controller or pyautogui
        self.on_status = on_status or (lambda _message: None)
        self.interval = max(0.2, min(float(interval), 2.0))
        self.max_steps = max(1, min(int(max_steps), MAX_STEPS_PER_SESSION))
        self.stop_event = threading.Event()
        self.thread = None
        self.last_reason = ""

    def start(self):
        if self.planner is None:
            raise GameAgentError("O planejador visual de IA não foi configurado.")
        if self.controller is None:
            raise GameAgentError("pyautogui não está disponível.")
        if self.thread is not None and self.thread.is_alive():
            raise GameAgentError("Uma sessão de jogo já está em andamento.")
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True, name="JARVIS-Game-Agent")
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _run(self):
        self.on_status("JARVIS GAMING: aguardando o jogo abrir")
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if self.stop_event.is_set():
                    return
                time.sleep(0.05)
            self.on_status("JARVIS GAMING: analisando a tela")
            for step in range(self.max_steps):
                if self.stop_event.is_set():
                    break
                frame, size = self.capture()
                raw = self.planner(frame, step)
                plan = parse_action_plan(raw)
                self.last_reason = plan["reason"]
                if plan["reason"]:
                    self.on_status("JARVIS GAMING: " + plan["reason"])
                if not plan["actions"] and not plan["done"]:
                    self.on_status("JARVIS GAMING: nenhuma ação segura foi proposta; sessão pausada para orientação do usuário.")
                    break
                execute_actions(plan["actions"], size, self.controller, self.stop_event)
                if plan["done"] or any(a["type"] == "stop" for a in plan["actions"]):
                    break
                deadline = time.monotonic() + self.interval
                while time.monotonic() < deadline:
                    if self.stop_event.is_set():
                        break
                    time.sleep(0.025)
            self.on_status("JARVIS GAMING: sessão encerrada")
        except Exception as exc:
            self.on_status("JARVIS GAMING: erro — " + str(exc)[:220])
        finally:
            self.stop_event.set()
