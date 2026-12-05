"""Safe WhatsApp handoff helpers for the JARVIS Windows build.

This module opens a WhatsApp chat with a prefilled draft and stores scheduled
reminders. It never presses Send or starts a call automatically.
"""
from __future__ import annotations

import json
import re
import uuid
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

class WhatsAppHub:
    def __init__(self, storage_path: str | Path | None = None):
        default = Path.home() / ".jarvis" / "whatsapp_reminders.json"
        self.storage_path = Path(storage_path) if storage_path else default

    @staticmethod
    def normalize_phone(phone: str) -> str:
        digits = re.sub(r"\D", "", str(phone or ""))
        if len(digits) in (10, 11):
            digits = "55" + digits
        if not 12 <= len(digits) <= 15:
            raise ValueError("Use o telefone com código do país, DDD e número.")
        return digits

    @classmethod
    def chat_url(cls, phone: str, message: str = "") -> str:
        number = cls.normalize_phone(phone)
        url = f"https://wa.me/{number}"
        if message.strip():
            url += "?text=" + quote(message.strip()[:2000])
        return url

    def open_message(self, phone: str, message: str) -> bool:
        if not message.strip():
            raise ValueError("A mensagem não pode ficar vazia.")
        return bool(webbrowser.open(self.chat_url(phone, message), new=2))

    def open_call(self, phone: str, video: bool = False) -> bool:
        # WhatsApp does not provide a supported public deep link to auto-start
        # voice/video calls. Open the chat; the user starts the call in-app.
        return bool(webbrowser.open(self.chat_url(phone), new=2))

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError, TypeError):
            return []

    def _write(self, items: list[dict]) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.storage_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.storage_path)

    def schedule_reminder(self, phone: str, message: str, when: datetime) -> str:
        number = self.normalize_phone(phone)
        if not message.strip():
            raise ValueError("A mensagem não pode ficar vazia.")
        if when.tzinfo is None:
            raise ValueError("Informe data e hora com fuso horário.")
        if when <= datetime.now(timezone.utc).astimezone(when.tzinfo):
            raise ValueError("O horário precisa estar no futuro.")
        item_id = uuid.uuid4().hex
        items = self._read()
        items.append({
            "id": item_id,
            "phone": number,
            "message": message.strip()[:2000],
            "when": when.isoformat(),
            "status": "pending",
        })
        self._write(items)
        return item_id

    def pending(self) -> list[dict]:
        return [x for x in self._read() if x.get("status") == "pending"]

    def open_scheduled(self, item_id: str) -> bool:
        items = self._read()
        for item in items:
            if item.get("id") == item_id and item.get("status") == "pending":
                ok = self.open_message(item["phone"], item["message"])
                if ok:
                    item["status"] = "opened_for_review"
                    self._write(items)
                return ok
        return False
