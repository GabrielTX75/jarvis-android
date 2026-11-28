"""Multimodal game-screen planner for JARVIS.

Frames are processed in memory. Cloud vision is used only when the user has
explicitly opted in; local mode is strict and never falls back to cloud.
"""
import base64

from api_services import ApiServiceError, _request


GAME_SYSTEM = (
    "You are JARVIS Gaming, an expert game-playing agent. Analyze the supplied "
    "current game screenshot and choose the strongest safe next move. Prioritize "
    "the actual game objective, survival, efficient progression and precise control. "
    "Do not claim actions happened unless visible in a later frame. Output ONLY JSON "
    "with keys reason, done and actions. actions must be a list of at most 6 items. "
    "Allowed keys: w,a,s,d,space,shift,ctrl,alt,e,q,f,r,t,g,h,y,u,o,p,n,0,1,2,3,4,5,6,7,8,9,enter,esc,tab,up,down,left,right,i,j,k,l,c,x,z,v,b,m,backspace,home,end,pageup,pagedown,insert,f1-f12. "
    "Allowed actions: {type:'press',key:'one allowed key',seconds:0.05..1.5}; "
    "{type:'click',x:0..1,y:0..1,button:'left|right'}; "
    "{type:'hold_mouse',button:'left|right',seconds:0.05..1.5}; "
    "{type:'scroll',amount:-5..5}; {type:'move',x:0..1,y:0..1}; "
    "{type:'wait',seconds:0..1.5}; {type:'stop'}. "
    "Coordinates are normalized to the screenshot. Keep actions short and reversible. "
    "Never use exploits, cheat clients, anti-cheat bypasses, account abuse, or actions "
    "against other players. If the game is multiplayer/competitive or its rules prohibit "
    "automation, return actions:[{type:'stop'}] and explain in reason. "
    "If you cannot infer the game or objective, ask the user to clarify in reason and "
    "return no actions. Do not invent screen elements."
)


def build_game_planner(*, prefer_local=False, local_model="llava",
                       gemini_key="", gemini_model="gemini-2.5-flash",
                       local_endpoint="http://127.0.0.1:11434", objective=""):
    """Return a planner callback(frame_bytes, step) bound to approved credentials."""
    task = str(objective or "").strip()[:1200] or "Jogue com eficiência e descubra o objetivo visível do jogo."
    recent_decisions = []

    def prompt_for(step):
        context = "\nDecisões recentes: " + " | ".join(recent_decisions[-5:]) if recent_decisions else ""
        return GAME_SYSTEM + "\nObjetivo solicitado pelo usuário: " + task + context + "\nPasso da sessão: " + str(step) + ". Analise o quadro atual."

    def remember(answer):
        recent_decisions.append(str(answer)[:350].replace("\n", " "))
        del recent_decisions[:-5]
        return answer

    if prefer_local:
        endpoint = str(local_endpoint or "").rstrip("/")
        if not endpoint.startswith(("http://127.0.0.1", "http://localhost")):
            raise ApiServiceError("A visão local só pode usar Ollama em localhost.")
        if not local_model or len(local_model) > 100:
            raise ApiServiceError("Informe um modelo local com suporte a imagens.")
        try:
            tags = _request(endpoint + "/api/tags", timeout=5)
        except Exception:
            raise ApiServiceError("O Ollama não respondeu em localhost. Inicie o serviço e confira o modelo multimodal.") from None
        available = {
            str(item.get("name", "")).strip()
            for item in (tags.get("models", []) if isinstance(tags, dict) else [])
            if isinstance(item, dict)
        }
        if local_model not in available:
            raise ApiServiceError("O modelo multimodal '" + local_model + "' não está instalado no Ollama. Nenhum download foi iniciado.")
        def local_planner(frame_bytes, step):
            image = base64.b64encode(frame_bytes).decode("ascii")
            data = _request(
                endpoint + "/api/chat", method="POST",
                headers={"Content-Type": "application/json"},
                payload={
                    "model": local_model,
                    "stream": False,
                    "messages": [{
                        "role": "user",
                        "content": prompt_for(step),
                        "images": [image],
                    }],
                    "options": {"temperature": 0.15},
                },
                timeout=60,
            )
            answer = data.get("message", {}).get("content", "")
            if not isinstance(answer, str) or not answer.strip():
                raise ApiServiceError("O modelo local não retornou um plano de jogo.")
            return remember(answer)
        return local_planner

    if not gemini_key:
        raise ApiServiceError(
            "A visão de jogos precisa de Gemini configurado ou de um modelo local multimodal no Ollama. "
            "Nenhuma captura foi enviada."
        )
    if not str(gemini_model).strip() or len(str(gemini_model)) > 120:
        raise ApiServiceError("Identificador do modelo de visão inválido.")

    def cloud_planner(frame_bytes, step):
        image = base64.b64encode(frame_bytes).decode("ascii")
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + str(gemini_model).strip()
            + ":generateContent?key="
            + __import__("urllib.parse", fromlist=["quote"]).quote(gemini_key, safe="")
        )
        data = _request(
            url, method="POST",
            headers={"Content-Type": "application/json"},
            payload={
                "contents": [{
                    "role": "user",
                    "parts": [
                        {"text": prompt_for(step)},
                        {"inline_data": {"mime_type": "image/jpeg", "data": image}},
                    ],
                }],
                "generationConfig": {"temperature": 0.15, "maxOutputTokens": 800},
            },
            timeout=60,
        )
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        answer = "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        if not answer.strip():
            raise ApiServiceError("O Gemini não retornou um plano de jogo.")
        return remember(answer)
    return cloud_planner
