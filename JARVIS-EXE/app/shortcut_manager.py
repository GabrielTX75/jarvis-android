"""User-configurable, allowlisted shortcuts for the JARVIS home screen."""

ALLOWED_SHORTCUTS = {
    "chat": "Conversa",
    "listen": "Iniciar escuta",
    "tools": "Controle do computador",
    "projects": "Projetos",
    "settings": "Configurações",
    "drive": "JARVIS Drive",
    "security": "Security Lab",
    "holograms": "Hologram Lab 3D",
}


def normalize_shortcuts(items):
    """Keep only valid, unique shortcuts; never load executable commands from config."""
    normalized = []
    seen = set()
    if not isinstance(items, list):
        return normalized
    for item in items:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action", "")).strip()
        name = " ".join(str(item.get("name", "")).split()).strip()
        if action not in ALLOWED_SHORTCUTS or not name or len(name) > 24:
            continue
        identity = (name.casefold(), action)
        if identity in seen:
            continue
        seen.add(identity)
        normalized.append({"name": name, "action": action})
        if len(normalized) >= 8:
            break
    return normalized


def add_shortcut(items, name, action):
    """Return a validated new list, or raise ValueError for invalid input."""
    name = " ".join(str(name or "").split()).strip()
    action = str(action or "").strip()
    if not name or len(name) > 24:
        raise ValueError("O nome deve ter entre 1 e 24 caracteres.")
    if action not in ALLOWED_SHORTCUTS:
        raise ValueError("Essa ação não está disponível para atalhos.")
    current = normalize_shortcuts(items)
    if len(current) >= 8:
        raise ValueError("O limite é de 8 atalhos personalizados.")
    if any(item["name"].casefold() == name.casefold() and item["action"] == action for item in current):
        raise ValueError("Esse atalho já existe.")
    return current + [{"name": name, "action": action}]
