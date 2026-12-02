"""Persistent desktop shortcut dock and once-per-day JARVIS briefing."""
import json
import threading
import tkinter as tk
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

BG = "#061625"
PANEL = "#09243a"
CYAN = "#39d9ff"
TEXT = "#eaf8ff"
MUTED = "#82a9bf"


class DesktopDock:
    def __init__(self, app, state_path):
        self.app = app
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load_state()
        self.dock = None
        self.brief = None
        self.brief_text = None
        self.news_status = None
        self.voice_button = None
        self._announcement_queue = []
        self._announcement_active = False
        self._build_dock()

    def _load_state(self):
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def _save_state(self):
        temp = self.state_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.state_path)

    def _build_dock(self):
        self.dock = tk.Toplevel(self.app.root)
        self.dock.title("JARVIS • Atalhos")
        self.dock.overrideredirect(True)
        self.dock.configure(bg=BG)
        self.dock.attributes("-topmost", True)
        width, height = min(980, self.dock.winfo_screenwidth() - 24), 54
        x = max(0, (self.dock.winfo_screenwidth() - width) // 2)
        self.dock.geometry(f"{width}x{height}+{x}+8")
        shell = tk.Frame(self.dock, bg=BG, highlightthickness=1, highlightbackground="#16749a")
        shell.pack(fill="both", expand=True)
        tk.Label(shell, text="◈ JARVIS", bg=BG, fg=CYAN,
                 font=("Segoe UI", 10, "bold"), padx=10).pack(side="left")
        shortcuts = [
            ("INÍCIO", self.app.focus_chat),
            ("IA", self.app.focus_chat),
            ("PROJETOS", self.app.new_project),
            ("CONTROLE", self.app.tools),
            ("SEGURANÇA", self.app.open_security_lab),
            ("MAPAS", self.app.drive),
            ("AGENDA", self.app.open_reminders),
            ("FERRAMENTAS", self.app.open_productivity_hub),
            ("NOTÍCIAS", self.show_daily_briefing),
            ("MÚSICA", self._open_music),
        ]
        for label, action in shortcuts:
            tk.Button(shell, text=label, command=action, cursor="hand2",
                      bg=PANEL, fg=TEXT, activebackground="#14506d",
                      activeforeground="white", relief="flat", bd=0,
                      padx=8, pady=7, font=("Segoe UI", 8, "bold")
                      ).pack(side="left", padx=2, pady=7)
        self.voice_button = tk.Button(
            shell, text="", command=self._toggle_announcements, cursor="hand2",
            bg="#123d58", fg=TEXT, activebackground="#14506d",
            activeforeground="white", relief="flat", bd=0,
            padx=7, pady=7, font=("Segoe UI", 8, "bold")
        )
        self.voice_button.pack(side="left", padx=(4, 2), pady=7)
        self._update_voice_button()
        self.clock_label = tk.Label(shell, text="", bg=BG, fg=MUTED,
                                    font=("Segoe UI", 9, "bold"), padx=8)
        self.clock_label.pack(side="right")
        self._tick_clock()
        self.dock.protocol("WM_DELETE_WINDOW", self.dock.withdraw)

    def _tick_clock(self):
        if self.dock is None or not self.dock.winfo_exists():
            return
        self.clock_label.configure(text=datetime.now().strftime("%H:%M"))
        self.dock.after(15000, self._tick_clock)

    def _open_music(self):
        import webbrowser
        webbrowser.open("https://open.spotify.com/")

    def _announcements_enabled(self):
        return bool(self.state.get("voice_announcements", True))

    def _update_voice_button(self):
        if self.voice_button is not None and self.voice_button.winfo_exists():
            label = "VOZ ON" if self._announcements_enabled() else "VOZ OFF"
            self.voice_button.configure(text=label)

    def _toggle_announcements(self):
        enabled = not self._announcements_enabled()
        self.state["voice_announcements"] = enabled
        self._save_state()
        self._update_voice_button()
        if enabled:
            self._queue_announcement("Narração dos painéis do JARVIS ativada.")
        else:
            self._announcement_queue.clear()
            self.app.add("JARVIS", "Narração dos painéis desativada. A barra continua funcionando.")

    def _queue_announcement(self, message):
        if not self._announcements_enabled():
            return
        message = " ".join(str(message or "").split()).strip()
        if not message:
            return
        self._announcement_queue.append(message[:650])
        self._speak_next_announcement()

    def _speak_next_announcement(self):
        if self._announcement_active or not self._announcement_queue:
            return
        try:
            if not self.app.root.winfo_exists():
                return
            if getattr(self.app, "speech_active", False):
                self.app.root.after(300, self._speak_next_announcement)
                return
            message = self._announcement_queue.pop(0)
            self._announcement_active = True
            self.app.speak(message)
            self.app.root.after(250, self._watch_announcement)
        except Exception:
            self._announcement_active = False

    def _watch_announcement(self):
        try:
            if not self.app.root.winfo_exists():
                self._announcement_active = False
                return
            if getattr(self.app, "speech_active", False):
                self.app.root.after(250, self._watch_announcement)
                return
            self._announcement_active = False
            if self._announcement_queue:
                self.app.root.after(100, self._speak_next_announcement)
        except Exception:
            self._announcement_active = False

    def _on_news_loaded(self, message):
        self._replace_news(message)
        title = next(
            (line[2:].strip() for line in str(message).splitlines()
             if line.startswith("• ") and len(line) > 2),
            ""
        )
        if title:
            self._queue_announcement("Notícias e tecnologia atualizadas. Destaque: " + title)
        elif "indisponíveis" in str(message).lower() or "não foi possível" in str(message).lower():
            self._queue_announcement("Não consegui atualizar as notícias agora. A seção está disponível no painel.")

    def _on_weather_loaded(self, message):
        self._replace_section("CLIMA", message)
        text = str(message)
        if "não foi possível" in text.lower():
            self._queue_announcement("Não consegui atualizar o clima agora.")
        elif "configure sua cidade" in text.lower():
            self._queue_announcement("Para mostrar o clima, configure sua cidade nas configurações do JARVIS.")
        else:
            short = text.split(" — ", 1)[-1].split("; ", 1)[0]
            self._queue_announcement("Clima atualizado. " + short)

    def on_first_user_call(self):
        today = datetime.now().date().isoformat()
        if self.state.get("last_briefing_date") == today:
            return
        self.show_daily_briefing(mark_daily=True)

    def show_daily_briefing(self, mark_daily=False):
        if self.brief is not None and self.brief.winfo_exists():
            self.brief.deiconify()
            self.brief.lift()
            return
        self.brief = tk.Toplevel(self.app.root)
        self.brief.title("JARVIS • Briefing diário")
        self.brief.configure(bg=BG)
        self.brief.geometry("780x560")
        self.brief.minsize(620, 420)
        self.brief.attributes("-topmost", True)
        self.brief.protocol("WM_DELETE_WINDOW", self._collapse_brief)
        header = tk.Frame(self.brief, bg="#061625", padx=18, pady=14)
        header.pack(fill="x")
        tk.Label(header, text="BRIEFING DIÁRIO", bg="#061625", fg=CYAN,
                 font=("Segoe UI", 17, "bold")).pack(anchor="w")
        tk.Label(header, text=datetime.now().strftime("%A, %d/%m/%Y • %H:%M"),
                 bg="#061625", fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        body = tk.Frame(self.brief, bg=BG, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        self.brief_text = tk.Text(body, bg="#041321", fg=TEXT, insertbackground=TEXT,
                                  wrap="word", relief="flat", padx=14, pady=12,
                                  font=("Segoe UI", 10))
        self.brief_text.pack(fill="both", expand=True)
        self.brief_text.tag_configure("heading", foreground=CYAN,
                                      font=("Segoe UI", 10, "bold"))
        self.brief_text.tag_configure("muted", foreground=MUTED)
        self._insert_briefing()
        footer = tk.Frame(self.brief, bg="#061625", padx=14, pady=10)
        footer.pack(fill="x")
        tk.Label(footer, text="A barra de atalhos permanece disponível no topo.",
                 bg="#061625", fg=MUTED, font=("Segoe UI", 8)).pack(side="left")
        tk.Button(footer, text="RECOLHER PAINÉIS", command=self._collapse_brief,
                  bg="#075d85", fg="white", activebackground="#087eaa",
                  relief="flat", padx=12, pady=8,
                  font=("Segoe UI", 9, "bold")).pack(side="right")
        if mark_daily:
            self.state["last_briefing_date"] = datetime.now().date().isoformat()
            self._save_state()
        self._load_news_async()
        self._load_weather_async()
        agenda = self._agenda_text()
        if agenda.startswith("Nenhum compromisso"):
            agenda_summary = "Você não tem compromissos futuros cadastrados."
        elif agenda.startswith("Não foi possível"):
            agenda_summary = "Não consegui consultar sua agenda local."
        else:
            agenda_summary = "Sua agenda tem estes próximos itens: " + agenda.replace("\n", ". ")
        self._queue_announcement(
            "Briefing diário aberto. " + agenda_summary +
            " Estou carregando notícias e clima. A barra de atalhos continua no topo."
        )

    def _insert(self, heading, body):
        self.brief_text.insert("end", heading + "\n", "heading")
        self.brief_text.insert("end", body.rstrip() + "\n\n")

    def _insert_briefing(self):
        self.brief_text.configure(state="normal")
        self.brief_text.delete("1.0", "end")
        self._insert("AGENDA E TAREFAS", self._agenda_text())
        self._insert("NOTÍCIAS E TECNOLOGIA", "Consultando notícias atuais…")
        self._insert("CLIMA", "Consultando previsão para a cidade configurada…")
        self._insert("TRÂNSITO", "Indisponível: não há fonte de trânsito ou rota em tempo real conectada.")
        self._insert("MAPAS", "Atalho disponível: abre o JARVIS Drive / Google Maps. Localização automática não está ativada.")
        self._insert("ESTUDOS", "Posso abrir a conversa para revisar conteúdos, resolver questões e organizar tarefas.")
        self.brief_text.configure(state="disabled")

    def _agenda_text(self):
        try:
            items = self.app.reminders.upcoming(limit=8)
        except Exception:
            return "Não foi possível ler os lembretes locais."
        if not items:
            return "Nenhum compromisso futuro cadastrado nos lembretes locais."
        lines = []
        for item in items:
            try:
                when = datetime.fromisoformat(item["when"]).strftime("%d/%m %H:%M")
            except Exception:
                when = "horário não reconhecido"
            lines.append("• " + when + " — " + str(item.get("title", "Compromisso")))
        return "\n".join(lines)

    def _load_news_async(self):
        key = ""
        try:
            import keyring
            key = keyring.get_password("JARVIS", "tavily_key") or ""
        except Exception:
            key = ""
        if not key:
            self._replace_news("Notícias atuais indisponíveis: configure e teste a chave Tavily em Configurações.")
            return

        def worker():
            try:
                from api_services import tavily_search
                result = tavily_search(
                    key,
                    "principais notícias de hoje no Brasil e no mundo, tecnologia, inteligência artificial, cibersegurança e esportes",
                    max_results=6
                )
                chunks = []
                if result.get("answer"):
                    chunks.append(result["answer"])
                for item in result.get("results", [])[:5]:
                    chunks.append("• " + item.get("title", "Notícia") + "\n  " + item.get("content", ""))
                message = "\n\n".join(chunks) or "A pesquisa não retornou notícias."
            except Exception as exc:
                message = "Não foi possível atualizar notícias: " + str(exc)
            try:
                self.app.root.after(0, lambda value=message: self._on_news_loaded(value))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True, name="JARVIS-Daily-News").start()

    def _load_weather_async(self):
        city = str(self.app.config.get("location_label") or "").strip()
        if not city:
            self._on_weather_loaded("Configure sua cidade em Configurações. O JARVIS não usa GPS nem localização automática.")
            return

        def worker():
            try:
                query = urllib.parse.urlencode({"name": city, "count": 1, "language": "pt", "format": "json"})
                geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + query
                with urllib.request.urlopen(geo_url, timeout=12) as response:
                    geo = json.loads(response.read(300000).decode("utf-8"))
                places = geo.get("results") or []
                if not places:
                    raise RuntimeError("Cidade não encontrada. Confira o nome salvo nas Configurações.")
                place = places[0]
                params = urllib.parse.urlencode({
                    "latitude": place["latitude"], "longitude": place["longitude"],
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                    "timezone": "auto"
                })
                with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + params, timeout=12) as response:
                    forecast = json.loads(response.read(300000).decode("utf-8"))
                current = forecast.get("current") or {}
                labels = {
                    0: "céu limpo", 1: "predominantemente limpo", 2: "parcialmente nublado",
                    3: "nublado", 45: "nevoeiro", 48: "nevoeiro com gelo",
                    51: "garoa leve", 53: "garoa moderada", 55: "garoa intensa",
                    61: "chuva leve", 63: "chuva moderada", 65: "chuva forte",
                    71: "neve leve", 73: "neve moderada", 75: "neve forte",
                    80: "pancadas leves", 81: "pancadas moderadas", 82: "pancadas fortes",
                    95: "trovoadas", 96: "trovoadas com granizo leve", 99: "trovoadas com granizo forte"
                }
                code = current.get("weather_code")
                description = labels.get(code, "condição não classificada")
                message = (
                    f"{place.get('name', city)}, {place.get('country', '')} — {description}. "
                    f"Temperatura: {current.get('temperature_2m', '—')} °C; "
                    f"Sensação térmica: {current.get('apparent_temperature', '—')} °C; "
                    f"umidade: {current.get('relative_humidity_2m', '—')}%; "
                    f"vento: {current.get('wind_speed_10m', '—')} km/h. "
                    f"Atualizado: {current.get('time', 'horário indisponível')}. Fonte: Open-Meteo."
                )
            except Exception as exc:
                message = "Não foi possível consultar o clima: " + str(exc)
            try:
                self.app.root.after(0, lambda value=message: self._on_weather_loaded(value))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True, name="JARVIS-Daily-Weather").start()

    def _replace_section(self, heading, message):
        if self.brief_text is None or not self.brief_text.winfo_exists():
            return
        content = self.brief_text.get("1.0", "end")
        marker = heading + "\n"
        start = content.find(marker)
        if start < 0:
            return
        body_start = start + len(marker)
        end = content.find("\n\n", body_start)
        if end < 0:
            end = len(content.rstrip("\n"))
        self.brief_text.configure(state="normal")
        self.brief_text.delete("1.0", "end")
        self.brief_text.insert("end", content[:body_start])
        self.brief_text.insert("end", message.rstrip())
        self.brief_text.insert("end", content[end:])
        self.brief_text.configure(state="disabled")

    def _replace_news(self, message):
        if self.brief_text is None or not self.brief_text.winfo_exists():
            return
        content = self.brief_text.get("1.0", "end")
        marker = "NOTÍCIAS E TECNOLOGIA\n"
        start = content.find(marker)
        if start < 0:
            return
        body_start = start + len(marker)
        end = content.find("\n\nCLIMA\n", body_start)
        if end < 0:
            return
        self.brief_text.configure(state="normal")
        self.brief_text.delete("1.0", "end")
        self.brief_text.insert("end", content[:body_start])
        self.brief_text.insert("end", message.rstrip())
        self.brief_text.insert("end", content[end:])
        self.brief_text.configure(state="disabled")

    def _collapse_brief(self):
        if self.brief is not None and self.brief.winfo_exists():
            self.brief.destroy()
        self.brief = None
        self.brief_text = None

    def close(self):
        self._collapse_brief()
        if self.dock is not None and self.dock.winfo_exists():
            self.dock.destroy()
        self.dock = None
