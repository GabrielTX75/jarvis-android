"""Minimal bridge between the particle WebView and the existing JARVIS core."""
import threading
import tkinter as tk
from pathlib import Path

import webview

from dashboard import JarvisApp


class JarvisBridge:
    def __init__(self, backend):
        self.backend = backend

    def _on_tk(self, callback, timeout=60):
        done = threading.Event()
        result = {}

        def run():
            try:
                result["value"] = callback()
            except Exception as exc:
                result["error"] = str(exc)
            finally:
                done.set()

        self.backend["root"].after(0, run)
        if not done.wait(timeout):
            raise TimeoutError("O núcleo do JARVIS não respondeu a tempo.")
        if "error" in result:
            raise RuntimeError(result["error"])
        return result.get("value")

    def send_message(self, text):
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "error": "Mensagem vazia."}
        if len(text) > 2000:
            raise ValueError("A mensagem ultrapassa o limite de 2.000 caracteres.")

        def send():
            app = self.backend["app"]
            app.entry.delete(0, "end")
            app.entry.insert(0, text)
            app.send()
            return {"ok": True}

        return self._on_tk(send)

    def toggle_voice(self):
        def toggle():
            app = self.backend["app"]
            if app.voice_session_active:
                app.stop_voice_session()
                return {"listening": False}
            app.listen()
            return {"listening": bool(app.voice_session_active)}

        return self._on_tk(toggle, timeout=120)

    def get_state(self):
        def state():
            app = self.backend["app"]
            return {
                "listening": bool(app.voice_session_active),
                "speaking": bool(app.speech_active),
                "busy": bool(app.busy),
                "status": str(app.status.get()),
            }

        return self._on_tk(state, timeout=5)

    def close(self):
        try:
            self.backend["root"].after(0, self.backend["app"].close)
        except Exception:
            pass


def main():
    backend = {}
    ready = threading.Event()
    startup_error = {}

    def run_tk_backend():
        try:
            root = tk.Tk()
            app = JarvisApp(root)
            app.external_ui = True
            root.withdraw()
            # The EXE is voice-first: typed messages are also read aloud.
            app.config["speak_replies"] = True
            backend.update(root=root, app=app)
            ready.set()
            root.mainloop()
        except Exception as exc:
            startup_error["error"] = str(exc)
            ready.set()

    worker = threading.Thread(target=run_tk_backend, daemon=True, name="JARVIS-Tk-Core")
    worker.start()
    if not ready.wait(30):
        raise RuntimeError("O núcleo gráfico interno não iniciou em 30 segundos.")
    if "error" in startup_error:
        raise RuntimeError("Falha ao iniciar o núcleo JARVIS: " + startup_error["error"])

    html_path = Path(__file__).with_name("particle_ui.html")
    if not html_path.is_file():
        raise FileNotFoundError("Interface particle_ui.html não encontrada: " + str(html_path))

    bridge = JarvisBridge(backend)
    window = webview.create_window(
        "JARVIS",
        url=html_path.resolve().as_uri(),
        js_api=bridge,
        width=1100,
        height=900,
        min_size=(560, 620),
        background_color="#000000",
        text_select=True,
        confirm_close=True,
    )
    try:
        webview.start(gui="edgechromium", debug=False, private_mode=False)
    finally:
        bridge.close()


if __name__ == "__main__":
    main()
