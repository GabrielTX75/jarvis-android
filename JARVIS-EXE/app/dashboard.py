"""JARVIS EXE holographic command-center UI.

Real system values are shown only when the OS exposes them. Optional voice and
system-monitoring dependencies fail closed with an explanatory message.
"""
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from pathlib import Path
from datetime import datetime, timedelta
from reminders import ReminderManager, parse_reminder
from core import CommandRouter, ModuleRegistry, ModuleStatus
from urllib.parse import quote_plus, quote
from api_services import ApiServiceError, brapi_quote, chat_with_fallback, gemini_chat, groq_chat, tavily_search
from agents import names as agent_names, system_instruction as agent_instruction
from memory_store import LocalMemory
from access_control import AccessController, PERSONAL, SCHOOL
from voice_session import classify_confirmation, run_continuous_session

import keyring
from desktop_tools import capture_screen, read_screen_text
from project_workspace import create_project, write_project_file
from vscode_integration import create_generated_project, open_in_vscode, run_project_task
from defensive_audit import audit_folder
from hologram_lab import HologramLab
from money_lab import MoneyLab
from security_lab import SecurityLab
from internal_browser import InternalBrowser
from desktop_control import DesktopControlWindow

try:
    from winotify import Notification, audio
except Exception:
    Notification = None
    audio = None
try:
    import psutil
except Exception:
    psutil = None
try:
    import speech_recognition as sr
except Exception:
    sr = None
try:
    import edge_tts
except Exception:
    edge_tts = None
try:
    import pygame
except Exception:
    pygame = None
try:
    import pyttsx3
except Exception:
    pyttsx3 = None

APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "Jarvis"
CONFIG_FILE = APP_DIR / "settings.json"
BG = "#030b15"
PANEL = "#071827"
CARD = "#0a2033"
CARD2 = "#0c2940"
CYAN = "#39d9ff"
BLUE = "#168dff"
TEXT = "#eaf8ff"
MUTED = "#82a9bf"
GREEN = "#31e58d"
AMBER = "#ffbd4a"
RED = "#ff667a"

SYSTEM = (
    "Você é o JARVIS, assistente em português do Brasil. Seja claro, útil e honesto. "
    "Só confirme uma ação local depois que o módulo correspondente retornar sucesso. "
    "Se não houver ferramenta conectada, explique a limitação sem fingir execução. "
    "Nunca invente dados do sistema, localização, preços ou resultados de auditoria. "
    "Quando o usuário pedir explicitamente para criar um projeto, programa ou arquivo no computador, ou criar e executar código, "
    "responda normalmente e acrescente ao final um único bloco delimitado por "
    "[[JARVIS_WORKSPACE_ACTION]] e [[/JARVIS_WORKSPACE_ACTION]]. O conteúdo interno "
    "deve ser JSON válido com as chaves name e files; cada item de files tem path e content. "
    "Exemplo de estrutura: {\"name\":\"meu_app\",\"files\":[{\"path\":\"main.py\",\"content\":\"print(1)\"}]}. "
    "Não use Markdown dentro do JSON. Inclua somente arquivos de texto de código/configuração; "
    "nunca inclua segredos, executáveis ou instruções para execução automática. "
    "Para um projeto Python executável, inclua main.py como ponto de entrada. "
    "O JARVIS pedirá confirmação separada antes de gravar arquivos e antes de executar main.py. "
    "O JARVIS pedirá confirmação antes de abrir o VS Code. "
    "Se o usuário só pedir um exemplo ou explicação, não gere esse bloco."
)

class JarvisApp:
    def __init__(self, root):
        self.root = root
        root.title("JARVIS — Central de Comando")
        screen_width = root.winfo_screenwidth()
        screen_height = root.winfo_screenheight()
        window_width = min(1360, max(1024, screen_width - 48))
        window_height = min(850, max(640, screen_height - 96))
        root.geometry(f"{window_width}x{window_height}")
        root.minsize(1024, 640)
        root.configure(bg=BG)
        APP_DIR.mkdir(parents=True, exist_ok=True)
        self.config = self.load_config()
        from project_workspace import ROOT as PROJECT_ROOT
        self.access = AccessController(self.config.get("access_mode", PERSONAL), PROJECT_ROOT, APP_DIR / "access_audit.jsonl")
        self.access_mode_state = tk.StringVar(value="PERFIL: " + self.access.mode.upper())
        self.reminders = ReminderManager(APP_DIR / "reminders.json")
        self.memory = LocalMemory(APP_DIR / "memory.json")
        self.agent_var = tk.StringVar(value="Geral")
        self.command_router = CommandRouter()
        self.command_router.register("vscode", self.try_vscode_command, priority=5)
        self.command_router.register("project_tasks", self.try_project_task_command, priority=6)
        self.command_router.register("reminders", self.try_reminder_command, priority=10)
        self.command_router.register("browser", self.try_browser_command, priority=20)
        self.modules = ModuleRegistry()
        self.modules.register(ModuleStatus("ai", "IA conversacional", ("chat",), True, "Usa o provedor configurado"))
        self.modules.register(ModuleStatus("reminders", "Lembretes", ("notifications", "calendar_local"), True, "Armazenamento local; EXE precisa permanecer aberto"))
        self.modules.register(ModuleStatus("browser", "Navegador interno", ("web_navigation",), True, "Abre páginas; pesquisa API dedicada ainda não conectada"))
        self.modules.register(ModuleStatus("maps", "Mapas e rotas", ("maps", "routes"), False, "Abre Google Maps; GPS e Routes API ainda não conectados"))
        self.modules.register(ModuleStatus("holograms", "Hologramas 3D", ("3d", "hand_tracking"), True, "Laboratório esquemático; webcam opcional"))
        self.modules.register(ModuleStatus("security", "Segurança defensiva", ("static_audit", "event_monitoring"), True, "Auditoria local e logs fornecidos; sem contenção remota"))
        self.modules.register(ModuleStatus("finance", "Análise financeira", ("market_data",), False, "Sem provedor de cotações conectado"))
        self.history = [{"role": "system", "content": SYSTEM}]
        self.busy = False
        self.voice_session_active = False
        self.voice_thread = None
        self.voice_stop_event = threading.Event()
        self.voice_resume_event = threading.Event()
        self.voice_resume_event.set()
        self.voice_error = None
        self.pending_voice_action = None
        self.pending_voice_timeout = None
        self.speech_active = False
        self.voice_button = None
        self.voice_state = None
        self.monitor_open = False
        self.internal_browser = None
        self.started_at = time.time()
        self.status = tk.StringVar(value="PRONTO")
        self.connection = tk.StringVar(value="IA NÃO CONFIGURADA")
        self.location = tk.StringVar(value="Localização: não configurada")
        self._build()
        self.ai_state.set("IA: configurada" if (keyring.get_password("JARVIS", "groq_key") or keyring.get_password("JARVIS", "api_key") or keyring.get_password("JARVIS", "gemini_key")) else "IA: não configurada")
        self.location.set("Localização: " + (self.config.get("location_label") or "não configurada"))
        self._tick()
        self.add("JARVIS", "Central de comando iniciada. Configure a IA para conversar.")
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def load_config(self):
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        return {
            "endpoint": data.get("endpoint", "https://api.groq.com/openai/v1/chat/completions"),
            "model": data.get("model", "openai/gpt-oss-120b"),
            "local_model": data.get("local_model", "llama3.2:3b"),
            "prefer_local": bool(data.get("prefer_local", False)),
            "api_key": keyring.get_password("JARVIS", "api_key") or "",
            "location_label": data.get("location_label", ""),
            "speak_replies": bool(data.get("speak_replies", False)),
            "access_mode": data.get("access_mode", PERSONAL) if data.get("access_mode", PERSONAL) in {PERSONAL, SCHOOL} else PERSONAL
        }

    def save_config(self):
        safe = {k: v for k, v in self.config.items() if k != "api_key"}
        CONFIG_FILE.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")

    def panel(self, parent, title=None, padding=12):
        box = tk.Frame(
            parent, bg=PANEL, padx=padding, pady=padding,
            highlightthickness=1, highlightbackground="#153b54"
        )
        if title:
            tk.Label(
                box, text=title.upper(), bg=PANEL, fg="#8edff4",
                font=("Segoe UI", 8, "bold")
            ).pack(anchor="w", pady=(0, 10))
        return box

    def button(self, parent, text, command, accent=False, compact=False):
        normal = "#087da4" if accent else "#102d43"
        hover = "#0b9bc8" if accent else "#19425d"
        widget = tk.Button(
            parent, text=text, command=command, cursor="hand2",
            bg=normal, fg="#effaff", activebackground=hover,
            activeforeground="#ffffff", relief="flat", bd=0,
            padx=(11 if compact else 15), pady=(7 if compact else 10),
            font=("Segoe UI", 8 if compact else 9, "bold"),
            anchor="w", highlightthickness=1,
            highlightbackground=("#159ac0" if accent else "#1a4059"),
            highlightcolor="#35d9ff"
        )
        widget.bind("<Enter>", lambda _e, w=widget, c=hover: w.configure(bg=c))
        widget.bind("<Leave>", lambda _e, w=widget, c=normal: w.configure(bg=c))
        return widget

    def _build(self):
        self._styles()
        self.root.configure(bg=BG)

        # Top bar: brand, live state and clock.
        header = tk.Frame(
            self.root, bg="#061522", padx=22, pady=13,
            highlightthickness=1, highlightbackground="#15384f"
        )
        header.pack(fill="x")
        brand = tk.Frame(header, bg="#061522")
        brand.pack(side="left")
        mark = tk.Canvas(brand, width=38, height=38, bg="#061522", highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        mark.create_oval(3, 3, 35, 35, outline=CYAN, width=2)
        mark.create_oval(10, 10, 28, 28, outline=BLUE, width=1)
        mark.create_text(19, 19, text="J", fill=TEXT, font=("Segoe UI", 17, "bold"))
        identity = tk.Frame(brand, bg="#061522")
        identity.pack(side="left")
        tk.Label(identity, text="JARVIS", bg="#061522", fg=TEXT,
                 font=("Segoe UI", 19, "bold")).pack(anchor="w")
        tk.Label(identity, text="PERSONAL COMMAND SYSTEM",
                 bg="#061522", fg=MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")

        live = tk.Frame(header, bg="#061522")
        live.pack(side="left", expand=True, padx=30)
        self.status_label = tk.Label(
            live, textvariable=self.status, bg="#092b3b", fg=GREEN,
            font=("Segoe UI", 9, "bold"), padx=16, pady=7,
            highlightthickness=1, highlightbackground="#15516a"
        )
        self.status_label.pack(anchor="center")
        tk.Label(live, textvariable=self.connection, bg="#061522", fg=MUTED,
                 font=("Segoe UI", 8)).pack(pady=(4, 0))

        right_header = tk.Frame(header, bg="#061522")
        right_header.pack(side="right")
        self.clock = tk.Label(right_header, text="--:--:--", bg="#061522",
                              fg=TEXT, font=("Segoe UI", 17, "bold"))
        self.clock.pack(anchor="e")
        self.date_label = tk.Label(right_header, text="", bg="#061522",
                                   fg=MUTED, font=("Segoe UI", 8))
        self.date_label.pack(anchor="e")
        tk.Label(right_header, textvariable=self.access_mode_state,
                 bg="#061522", fg=CYAN, font=("Segoe UI", 7, "bold")).pack(anchor="e", pady=(3, 0))

        # Three-column workspace with clear hierarchy and less visual noise.
        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True, padx=14, pady=12)
        shell.grid_columnconfigure(0, minsize=218, weight=0)
        shell.grid_columnconfigure(1, weight=1)
        shell.grid_columnconfigure(2, minsize=236, weight=0)
        shell.grid_rowconfigure(0, weight=1)

        sidebar = tk.Frame(shell, bg=BG)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        nav_card = self.panel(sidebar, "Navegação", 12)
        nav_card.pack(fill="x", pady=(0, 10))
        for label, action in [
            ("⌂   Visão geral", self.focus_chat),
            ("✧   Conversar com IA", self.focus_chat),
            ("▣   Projetos e código", self.new_project),
            ("⌘   Controle do PC", self.tools),
            ("⬡   Segurança defensiva", self.open_security_lab),
            ("⚙   Configurações", self.settings),
        ]:
            self.button(nav_card, label, action, compact=True).pack(fill="x", pady=3)

        modules = self.panel(sidebar, "Seus módulos", 12)
        modules.pack(fill="both", expand=True)
        module_items = [
            ("Auditoria de projetos", self.audit_local),
            ("Security Lab", self.open_security_lab),
            ("JARVIS Money", self.open_money_lab),
            ("JARVIS Drive", self.drive),
            ("Laboratório 3D", self.open_hologram_lab),
            ("Arquivos e projetos", self.open_projects_folder),
            ("Lembretes", self.open_reminders),
            ("Memória local", self.manage_memory),
        ]
        for label, action in module_items:
            self.button(modules, label, action, compact=True).pack(fill="x", pady=2)
        tk.Label(
            modules, text="Os módulos indicam recursos disponíveis. Integrações externas só aparecem como conectadas quando configuradas.",
            bg=PANEL, fg=MUTED, wraplength=184, justify="left",
            font=("Segoe UI", 7)
        ).pack(anchor="w", pady=(12, 0))

        center = tk.Frame(shell, bg=BG)
        center.grid(row=0, column=1, sticky="nsew", padx=2)
        center.grid_columnconfigure(0, weight=1)
        center.grid_rowconfigure(1, weight=1)

        hero = tk.Frame(
            center, bg="#02091e", height=310,
            highlightthickness=1, highlightbackground="#17617c"
        )
        hero.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hero.grid_propagate(False)
        hero.grid_columnconfigure(0, weight=1)
        hero.grid_rowconfigure(0, weight=1)
        self.hero = tk.Canvas(hero, bg="#02091e", highlightthickness=0, height=310)
        self.hero.grid(row=0, column=0, sticky="nsew")
        self.hero.bind("<Configure>", lambda _e: self.draw_core())
        self.hero.bind("<Button-1>", lambda _e: self.focus_chat())
        self.hero_phase = 0

        chat_panel = self.panel(center, None, 12)
        chat_panel.grid(row=1, column=0, sticky="nsew")
        chat_panel.grid_rowconfigure(1, weight=1)
        chat_panel.grid_columnconfigure(0, weight=1)
        chat_header = tk.Frame(chat_panel, bg=PANEL)
        chat_header.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        chat_header.grid_columnconfigure(0, weight=1)
        tk.Label(chat_header, text="CONVERSA", bg=PANEL, fg=CYAN,
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(chat_header, text="AGENTE", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 7, "bold")).grid(row=0, column=1, padx=(8, 5))
        self.agent_picker = ttk.Combobox(
            chat_header, textvariable=self.agent_var, values=agent_names(),
            state="readonly", width=15, style="Jarvis.TCombobox"
        )
        self.agent_picker.grid(row=0, column=2, sticky="e")

        transcript = tk.Frame(chat_panel, bg="#041321")
        transcript.grid(row=1, column=0, sticky="nsew")
        transcript.grid_rowconfigure(0, weight=1)
        transcript.grid_columnconfigure(0, weight=1)
        self.chat = tk.Text(
            transcript, bg="#041321", fg=TEXT, insertbackground=TEXT,
            wrap="word", font=("Segoe UI", 9), relief="flat",
            padx=15, pady=13, state="disabled", height=10,
            borderwidth=0, selectbackground="#15516a"
        )
        self.chat.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(transcript, orient="vertical", command=self.chat.yview,
                               style="Jarvis.Vertical.TScrollbar")
        scroll.grid(row=0, column=1, sticky="ns")
        self.chat.configure(yscrollcommand=scroll.set)
        self.chat.tag_configure("speaker", foreground=CYAN, font=("Segoe UI", 9, "bold"),
                                spacing1=5, spacing3=2)
        self.chat.tag_configure("error", foreground=RED)
        self.chat.tag_configure("system", foreground=MUTED)

        input_wrap = tk.Frame(chat_panel, bg=PANEL)
        input_wrap.grid(row=2, column=0, sticky="ew", pady=(11, 0))
        input_wrap.grid_columnconfigure(0, weight=1)
        self.entry = tk.Entry(
            input_wrap, bg="#09243a", fg=TEXT, insertbackground=CYAN,
            relief="flat", font=("Segoe UI", 10), bd=0,
            highlightthickness=1, highlightbackground="#1b4a64",
            highlightcolor=CYAN
        )
        self.entry.grid(row=0, column=0, sticky="ew", ipady=10, padx=(0, 7))
        self.entry.bind("<Return>", lambda _e: self.send())
        self.voice_button = self.button(input_wrap, "INICIAR VOZ", self.listen, compact=True)
        self.voice_button.grid(row=0, column=1, padx=3)
        self.button(input_wrap, "ENVIAR  ➤", self.send, accent=True, compact=True).grid(row=0, column=2, padx=(3, 0))
        self.voice_state = tk.StringVar(value="MICROFONE DESLIGADO")
        tk.Label(chat_panel, textvariable=self.voice_state, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 7, "bold")).grid(row=3, column=0, sticky="w", pady=(7, 0))

        right = tk.Frame(shell, bg=BG)
        right.grid(row=0, column=2, sticky="nsew", padx=(10, 0))
        status = self.panel(right, "Estado do sistema", 12)
        status.pack(fill="x", pady=(0, 10))
        self.ai_state = tk.StringVar(value="IA  •  não configurada")
        self.net_state = tk.StringVar(value="Rede  •  não verificada")
        self.security_state = tk.StringVar(value="Defesa  •  desligada")
        self.cpu_state = tk.StringVar(value="CPU  •  indisponível")
        self.mem_state = tk.StringVar(value="Memória  •  indisponível")
        self.disk_state = tk.StringVar(value="Disco  •  indisponível")
        self.battery_state = tk.StringVar(value="Bateria  •  indisponível")
        for var in [self.ai_state, self.net_state, self.security_state,
                    self.cpu_state, self.mem_state, self.disk_state, self.battery_state]:
            tk.Label(status, textvariable=var, bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=4)

        location = self.panel(right, "Localização", 12)
        location.pack(fill="x", pady=(0, 10))
        tk.Label(location, textvariable=self.location, bg=PANEL, fg=TEXT,
                 wraplength=190, justify="left", font=("Segoe UI", 8)).pack(anchor="w")
        self.button(location, "ABRIR MAPAS", self.drive, compact=True).pack(fill="x", pady=(9, 0))

        tools_card = self.panel(right, "Acesso rápido", 12)
        tools_card.pack(fill="both", expand=True)
        for label, action in [
            ("Calculadora", lambda: self.open_app("calc.exe", "Calculadora")),
            ("Bloco de notas", lambda: self.open_app("notepad.exe", "Bloco de Notas")),
            ("Navegador", self.open_browser),
            ("Capturar tela", self.screen_capture),
            ("Meus lembretes", self.open_reminders),
            ("Gerenciar memória", self.manage_memory),
        ]:
            self.button(tools_card, label, action, compact=True).pack(fill="x", pady=3)

        self.footer = tk.Label(
            self.root,
            text="JARVIS  •  Sessão local  •  Ações sensíveis exigem confirmação",
            bg="#061522", fg=MUTED, font=("Segoe UI", 7), pady=8
        )
        self.footer.pack(fill="x")

    def _styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Jarvis.TCombobox", fieldbackground="#0b263b",
            background="#0b263b", foreground=TEXT, arrowcolor=CYAN,
            bordercolor="#1a4a64", lightcolor="#1a4a64",
            darkcolor="#1a4a64", padding=6
        )
        style.map("Jarvis.TCombobox",
                  fieldbackground=[("readonly", "#0b263b")],
                  foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", "#0b263b")],
                  selectforeground=[("readonly", TEXT)])
        style.configure("Jarvis.Vertical.TScrollbar",
                        background="#12364d", troughcolor="#041321",
                        bordercolor="#041321", arrowcolor=CYAN)
        style.configure("Jarvis.TButton", background="#102d43",
                        foreground=TEXT, padding=(10, 8),
                        borderwidth=0, font=("Segoe UI", 9, "bold"))
        style.map("Jarvis.TButton", background=[("active", "#19425d")])

    def draw_core(self):
        """Render a rotating blue particle sphere inspired by the JARVIS hologram."""
        if not hasattr(self, "hero"):
            return
        import math

        canvas = self.hero
        canvas.delete("all")
        width = max(canvas.winfo_width(), 480)
        height = max(canvas.winfo_height(), 260)
        cx, cy = width * 0.5, height * 0.53
        radius = min(height * 0.37, width * 0.22, 132)
        phase = self.hero_phase * 0.018

        # Deep-blue HUD background with a subtle technical grid.
        for x in range(0, width, 42):
            canvas.create_line(x, 0, x, height, fill="#07172d")
        for y in range(0, height, 34):
            canvas.create_line(0, y, width, y, fill="#07172d")

        # Concentric holographic guide rings.
        for factor, color in ((1.38, "#0a3158"), (1.22, "#0b4778"), (1.08, "#103c70")):
            r = radius * factor
            canvas.create_oval(cx-r, cy-r, cx+r, cy+r, outline=color, width=1)
        canvas.create_oval(cx-radius*1.48, cy-radius*.38,
                           cx+radius*1.48, cy+radius*.38,
                           outline="#0b4778", width=1)

        # Fibonacci-distributed points projected onto a rotating sphere.
        points = []
        count = 116
        golden = math.pi * (3.0 - math.sqrt(5.0))
        for index in range(count):
            y = 1 - (index / float(count - 1)) * 2
            ring = math.sqrt(max(0.0, 1 - y*y))
            angle = golden * index + phase
            x = math.cos(angle) * ring
            z = math.sin(angle) * ring
            depth = z * math.cos(0.28) - y * math.sin(0.28)
            vertical = z * math.sin(0.28) + y * math.cos(0.28)
            px = cx + x * radius
            py = cy + vertical * radius
            points.append((px, py, depth, index))

        # Draw a restrained web of links between nearby particles.
        for i, (x1, y1, d1, _) in enumerate(points):
            for x2, y2, d2, _ in points[i+1:]:
                dx, dy = x2-x1, y2-y1
                distance = math.hypot(dx, dy)
                if distance < radius * 0.39 and (d1 + d2) > -0.45:
                    shade = "#12528b" if (d1 + d2) < 0.55 else "#1685d8"
                    canvas.create_line(x1, y1, x2, y2, fill=shade, width=1)

        # Particle glow and depth cue.
        for px, py, depth, index in points:
            if depth < -0.35:
                color, size = "#15508a", 1.2
            elif depth < 0.35:
                color, size = "#1688e8", 1.7
            else:
                color, size = "#43d9ff", 2.2
            pulse = 0.6 if (index + self.hero_phase) % 9 == 0 else 0
            dot = size + pulse
            canvas.create_oval(px-dot, py-dot, px+dot, py+dot,
                               fill=color, outline="")

        # Moving orbital markers make the sphere feel alive.
        for orbit in range(3):
            angle = phase * (1.0 + orbit * 0.18) + orbit * (math.tau / 3)
            ox = cx + math.cos(angle) * radius * 1.34
            oy = cy + math.sin(angle) * radius * 0.42
            canvas.create_oval(ox-3, oy-3, ox+3, oy+3,
                               fill="#66eaff", outline="")

        canvas.create_text(cx, 25, text="J.A.R.V.I.S",
                           fill="#f1f8ff", font=("Segoe UI", 25, "bold"))
        current_status = str(self.status.get()).upper()
        status_color = "#31e58d" if "PRONTO" in current_status or "ONLINE" in current_status else "#43d9ff"
        canvas.create_text(cx, height-18, text=current_status,
                           fill=status_color, font=("Segoe UI", 8, "bold"))
        self.hero_phase = (self.hero_phase + 1) % 10000
        self.root.after(90, self.draw_core)

    def _tick(self):
        now = time.localtime()
        self.clock.configure(text=time.strftime("%H:%M:%S", now))
        self.date_label.configure(text=time.strftime("%d/%m/%Y", now))
        self._system_stats()
        self._check_reminders()
        self.root.after(3000, self._tick)

    def _system_stats(self):
        if psutil is None:
            self.cpu_state.set("CPU: instale psutil")
            self.mem_state.set("Memória: instale psutil")
            self.disk_state.set("Disco: instale psutil")
            self.battery_state.set("Bateria: indisponível")
            return
        try:
            self.cpu_state.set(f"CPU: {psutil.cpu_percent()}%")
            self.mem_state.set(f"Memória: {psutil.virtual_memory().percent}%")
            self.disk_state.set(f"Disco: {psutil.disk_usage(str(Path.home().anchor or '/')).percent}%")
            battery = psutil.sensors_battery()
            self.battery_state.set(
                f"Bateria: {int(battery.percent)}%" if battery else "Bateria: não disponível neste PC"
            )
        except Exception:
            self.cpu_state.set("CPU: leitura indisponível")

    def add(self, who, msg, error=False):
        self.chat.configure(state="normal")
        self.chat.insert("end", who + "\n", "speaker")
        if error:
            self.chat.insert("end", str(msg) + "\n\n", "error")
        else:
            self.chat.insert("end", str(msg) + "\n\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def focus_chat(self):
        self.entry.focus_set()

    def _request_voice_confirmation(self, action, payload, message):
        """Queue one explicit action for spoken or typed confirmation."""
        if self.pending_voice_timeout is not None:
            try:
                self.root.after_cancel(self.pending_voice_timeout)
            except Exception:
                pass
        self.pending_voice_action = (action, payload)
        self.pending_voice_timeout = self.root.after(60000, self._expire_voice_confirmation)
        self.add("JARVIS • CONFIRMAÇÃO", message + " Diga 'confirmar' ou 'cancelar'.")
        if self.voice_session_active:
            self.voice_resume_event.clear()
            self.speak(message + " Diga confirmar ou cancelar.")
        else:
            self.add("JARVIS", "Você também pode digitar: confirmar ou cancelar.")

    def _expire_voice_confirmation(self):
        self.pending_voice_action = None
        self.pending_voice_timeout = None
        self.add("JARVIS", "A confirmação expirou. Nenhuma ação foi executada.")
        if self.voice_session_active and not self.speech_active:
            self.voice_resume_event.set()

    def _handle_pending_voice_confirmation(self, prompt):
        if self.pending_voice_action is None:
            return False
        decision = classify_confirmation(prompt)
        if decision is None:
            self.add("JARVIS", "Existe uma ação aguardando confirmação. Diga somente 'confirmar' ou 'cancelar'.")
            if self.voice_session_active:
                self.speak("Ação aguardando confirmação. Diga confirmar ou cancelar.")
            return True
        action, payload = self.pending_voice_action
        self.pending_voice_action = None
        if self.pending_voice_timeout is not None:
            try:
                self.root.after_cancel(self.pending_voice_timeout)
            except Exception:
                pass
        self.pending_voice_timeout = None
        if decision == "cancel":
            self.add("JARVIS", "Ação cancelada. Nada foi executado.")
            if self.voice_session_active:
                self.speak("Ação cancelada.")
            return True
        self.add("JARVIS", "Confirmação recebida. Vou executar a ação solicitada.")
        self._execute_pending_voice_action(action, payload)
        if not self.busy and not self.speech_active and self.pending_voice_action is None:
            self.voice_resume_event.set()
        return True

    def _execute_pending_voice_action(self, action, payload):
        if action == "create_project":
            self._save_generated_project(payload)
        elif action == "run_project_task":
            self._start_project_task(payload["name"], payload["task"])
        elif action == "open_vscode":
            self._open_vscode_project(payload)
        else:
            self.add("JARVIS", "Ação pendente desconhecida; nada foi executado.", True)

    def send(self):
        prompt = self.entry.get().strip()
        if not prompt or self.busy:
            return
        self.entry.delete(0, "end")
        self.add("VOCÊ", prompt)
        if self._handle_pending_voice_confirmation(prompt):
            return
        if self.try_memory_command(prompt):
            self.voice_resume_event.set()
            return
        if self.command_router.dispatch(prompt):
            if not self.speech_active:
                self.voice_resume_event.set()
            return
        self.history.append({"role": "user", "content": prompt})
        self.busy = True
        self.status.set("PROCESSANDO")
        self.ai_state.set("IA: processando")
        threading.Thread(target=self.ask, daemon=True).start()

    def ask(self):
        waiting_for_voice_confirmation = False
        try:
            request_history = [dict(item) for item in self.history]
            try:
                context = self.memory.prompt_context()
            except Exception as exc:
                context = ""
                message = "A memória protegida não pôde ser aberta; o arquivo foi preservado e a conversa seguirá sem esse contexto. " + str(exc)
                self.root.after(0, lambda value=message: self.add("MEMÓRIA LOCAL • ERRO", value, True))
            system_text = SYSTEM + "\n\n" + agent_instruction(self.agent_var.get())
            if context:
                system_text += "\n\n" + context
            if request_history and request_history[0].get("role") == "system":
                request_history[0]["content"] = system_text
            else:
                request_history.insert(0, {"role": "system", "content": system_text})
            prefer_local = bool(self.config.get("prefer_local"))
            # In local-only mode do not even retrieve cloud credentials.
            groq_key = "" if prefer_local else (
                keyring.get_password("JARVIS", "groq_key")
                or keyring.get_password("JARVIS", "api_key") or ""
            )
            gemini_key = "" if prefer_local else keyring.get_password("JARVIS", "gemini_key") or ""
            answer, provider = chat_with_fallback(
                request_history,
                prefer_local=prefer_local,
                local_model=self.config.get("local_model", "llama3.2:3b"),
                groq_key=groq_key,
                groq_model=self.config.get("model", "openai/gpt-oss-120b"),
                groq_endpoint=self.config.get("endpoint", "https://api.groq.com/openai/v1/chat/completions"),
                gemini_key=gemini_key,
            )
            workspace_action = self.extract_workspace_action(answer)
            waiting_for_voice_confirmation = bool(workspace_action and self.voice_session_active)
            if waiting_for_voice_confirmation:
                self.voice_resume_event.clear()
            if workspace_action:
                answer = re.sub(
                    r"\[\[JARVIS_WORKSPACE_ACTION\]\].*?\[\[/JARVIS_WORKSPACE_ACTION\]\]",
                    "", answer, flags=re.S
                ).strip()
            self.history.append({"role": "assistant", "content": answer})
            self.root.after(0, lambda a=answer, p=provider: self.add("JARVIS • " + p, a))
            if workspace_action:
                self.root.after(0, lambda action=workspace_action: self.apply_workspace_action(action))
            self.root.after(0, lambda: self.status.set("ONLINE"))
            self.root.after(0, lambda p=provider: self.ai_state.set("IA: " + p + " conectada"))
            if (self.config.get("speak_replies") or self.voice_session_active) and not workspace_action:
                self.speak(answer)
        except Exception as exc:
            msg = str(exc)
            self.root.after(0, lambda m=msg: self.add("ERRO", m, True))
            self.root.after(0, lambda: self.status.set("ERRO"))
            self.root.after(0, lambda: self.ai_state.set("IA: erro"))
        finally:
            self.busy = False
            if not self.speech_active and not waiting_for_voice_confirmation:
                self.voice_resume_event.set()

    def _voice_ui(self, listening, message=None):
        if self.voice_button is not None:
            self.voice_button.configure(
                text="■ PARAR ESCUTA" if listening else "🎙 INICIAR ESCUTA",
                state="normal",
                bg="#123d58" if listening else CARD2
            )
        if self.voice_state is not None:
            self.voice_state.set(message or (
                "ESCUTA CONTÍNUA ATIVA • CLIQUE PARA PARAR"
                if listening else "MICROFONE PRONTO • ÁUDIO ENVIADO AO GOOGLE"
            ))
        self.status.set("OUVINDO" if listening else "PRONTO")

    def listen(self):
        if self.voice_session_active:
            self.stop_voice_session()
            return
        if sr is None:
            messagebox.showinfo(
                "Comandos de voz",
                "O reconhecimento de fala não está disponível. Verifique SpeechRecognition e PyAudio."
            )
            return
        if not messagebox.askyesno(
            "Escuta contínua — privacidade",
            "O JARVIS enviará o áudio capturado ao serviço de reconhecimento do Google "
            "para transcrição em português do Brasil. O JARVIS não grava o áudio em arquivo. "
            "Deseja iniciar a escuta?"
        ):
            return
        if self.voice_thread is not None and self.voice_thread.is_alive():
            messagebox.showinfo(
                "Comandos de voz",
                "A sessão anterior ainda está encerrando. Aguarde um instante."
            )
            return

        self.voice_stop_event = threading.Event()
        self.voice_resume_event = threading.Event()
        self.voice_resume_event.set()
        self.voice_error = None
        self.voice_session_active = True
        self._voice_ui(True, "ESCUTA CONTÍNUA ATIVA • CLIQUE PARA PARAR")
        self.voice_thread = threading.Thread(
            target=self._listen_session_worker,
            daemon=True,
            name="JARVIS-Voice-Session"
        )
        self.voice_thread.start()

    def stop_voice_session(self):
        if not self.voice_session_active:
            return
        self.voice_stop_event.set()
        self.voice_resume_event.set()
        if self.voice_state is not None:
            self.voice_state.set("ENCERRANDO MICROFONE...")
        self.status.set("PRONTO")

    def _listen_session_worker(self):
        try:
            run_continuous_session(
                sr,
                self.voice_stop_event,
                self.voice_resume_event,
                on_text=lambda phrase: self.root.after(
                    0, lambda value=phrase: self._voice_text(value)
                ),
                on_status=lambda message: self.root.after(
                    0,
                    lambda value=message: self.voice_state.set(value)
                    if self.voice_state is not None and self.voice_session_active else None
                ),
                on_error=self._voice_session_error
            )
        except Exception as exc:
            self.voice_error = "MICROFONE INDISPONÍVEL"
            message = str(exc)
            try:
                self.root.after(
                    0, lambda value=message: self.add(
                        "VOZ", "Falha ao ouvir: " + value, True
                    )
                )
            except Exception:
                pass
        finally:
            try:
                self.root.after(0, self._voice_session_finished)
            except Exception:
                pass

    def _voice_session_error(self, message):
        self.voice_error = message
        self.voice_stop_event.set()
        self.voice_resume_event.set()

    def _voice_session_finished(self):
        self.voice_session_active = False
        message = self.voice_error or "MICROFONE DESATIVADO"
        self._voice_ui(False, message)
        self.voice_error = None

    def _voice_text(self, text):
        if not self.voice_session_active or self.voice_stop_event.is_set():
            self.voice_resume_event.set()
            return
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        if self.voice_state is not None:
            self.voice_state.set("COMANDO RECEBIDO • PROCESSANDO")
        self.send()

    def speak(self, text):
        """Speak with a fixed Brazilian Portuguese masculine neural voice."""
        self.speech_active = True

        def worker():
            temp_path = None
            try:
                if edge_tts is not None and pygame is not None:
                    import asyncio
                    import tempfile
                    voice = "pt-BR-AntonioNeural"
                    temp = tempfile.NamedTemporaryFile(prefix="jarvis_voice_", suffix=".mp3", delete=False)
                    temp_path = temp.name
                    temp.close()
                    async def generate():
                        communicate = edge_tts.Communicate(
                            text[:3500], voice=voice, rate="-6%", volume="+0%"
                        )
                        await communicate.save(temp_path)
                    asyncio.run(generate())
                    if not pygame.mixer.get_init():
                        pygame.mixer.init()
                    pygame.mixer.music.load(temp_path)
                    pygame.mixer.music.play()
                    while pygame.mixer.music.get_busy():
                        time.sleep(0.12)
                    pygame.mixer.music.unload()
                    return
                if pyttsx3 is not None:
                    engine = pyttsx3.init()
                    male_voice = None
                    for candidate in engine.getProperty("voices"):
                        name = (getattr(candidate, "name", "") or "").lower()
                        gender = (getattr(candidate, "gender", "") or "").lower()
                        langs = " ".join(
                            x.decode("utf-8", "ignore") if isinstance(x, bytes) else str(x)
                            for x in (getattr(candidate, "languages", []) or [])
                        ).lower()
                        male_hint = gender == "male" or any(
                            token in name for token in ("male", "antonio", "daniel", "ricardo")
                        )
                        portuguese = "pt" in langs or any(
                            token in name for token in ("portugu", "brazil", "brasil")
                        )
                        if male_hint and portuguese:
                            male_voice = candidate.id
                            break
                    if male_voice:
                        engine.setProperty("voice", male_voice)
                        engine.setProperty("rate", 158)
                        engine.setProperty("volume", 0.95)
                        engine.say(text[:3500])
                        engine.runAndWait()
                        engine.stop()
                        return
                self.root.after(0, lambda: self.add(
                    "VOZ", "Voz masculina pt-BR indisponível. Instale/ative a voz neural Antonio (pt-BR) e mantenha Edge TTS e pygame instalados."
                ))
            except Exception as exc:
                msg = str(exc)
                self.root.after(0, lambda m=msg: self.add("VOZ", "Falha na voz masculina: " + m, True))
            finally:
                if temp_path:
                    try:
                        os.unlink(temp_path)
                    except OSError:
                        pass
                self.speech_active = False
                if self.voice_session_active:
                    self.voice_resume_event.set()
        try:
            threading.Thread(target=worker, daemon=True, name="JARVIS-Text-To-Speech").start()
        except Exception:
            self.speech_active = False
            self.voice_resume_event.set()
            raise

    def require_access(self, action, resource=None, detail=None):
        if self.access.authorize(action, resource, detail):
            return True
        message = (
            "A ação '" + str(action) + "' não está liberada no perfil " + self.access.mode.upper() + ". "
            "No Modo Escola, o JARVIS não tenta contornar permissões ou políticas do computador."
        )
        self.add("PERMISSÕES", message, True)
        messagebox.showwarning("Permissão bloqueada", message)
        return False

    def settings(self):
        win = tk.Toplevel(self.root)
        win.title("Configurações e Cofre de APIs — JARVIS")
        win.configure(bg=PANEL)
        win.geometry("820x860")
        fields = {}
        tk.Label(win, text="PERFIL DE ACESSO AO COMPUTADOR", bg=PANEL, fg=CYAN,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=16, pady=(12, 4))
        mode_var = tk.StringVar(value=self.access.mode)
        mode_row = tk.Frame(win, bg=PANEL)
        mode_row.pack(fill="x", padx=16)
        ttk.Combobox(mode_row, textvariable=mode_var, state="readonly", width=18,
                     values=(PERSONAL, SCHOOL)).pack(side="left")
        tk.Label(mode_row,
                 text="Pessoal: ações locais confirmadas. Escola: perfil restrito, sempre sujeito ao Windows.",
                 bg=PANEL, fg=MUTED, wraplength=570, justify="left").pack(side="left", padx=10)
        api_services = {
            "groq": ("Groq API Key", "groq_key"),
            "gemini": ("Gemini API Key", "gemini_key"),
            "tavily": ("Tavily API Key", "tavily_key"),
            "brapi": ("brapi Token", "brapi_key"),
        }
        for label, key, secret in [
            ("Endpoint HTTPS da IA", "endpoint", False),
            ("Modelo na nuvem", "model", False),
            ("Modelo local Ollama", "local_model", False),
            ("Groq API Key (armazenada no Gerenciador de Credenciais)", "api_key", True),
            ("Localização salva (opcional; apenas rótulo)", "location_label", False)
        ]:
            tk.Label(win, text=label, bg=PANEL, fg=TEXT).pack(anchor="w", padx=16, pady=(10, 2))
            entry = tk.Entry(win, width=72, show="*" if secret else None,
                             bg="#09243a", fg=TEXT, insertbackground=TEXT, relief="flat")
            if not secret:
                entry.insert(0, self.config.get(key, ""))
            entry.pack(padx=16, ipady=6)
            fields[key] = entry

        prefer_local_var = tk.BooleanVar(value=bool(self.config.get("prefer_local", False)))
        tk.Checkbutton(
            win, text="Usar somente IA local (Ollama) — nenhuma mensagem será enviada à nuvem",
            variable=prefer_local_var, bg=PANEL, fg=CYAN, selectcolor="#09243a",
            activebackground=PANEL, activeforeground=TEXT
        ).pack(anchor="w", padx=16, pady=(10, 2))
        tk.Label(win, text="COFRE DE APIs — os campos secretos ficam vazios ao abrir.",
                 bg=PANEL, fg=CYAN, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=16, pady=(16, 4))
        api_entries = {"groq": fields["api_key"]}
        api_status = {}
        for service, (label, credential_name) in api_services.items():
            if service == "groq":
                parent = tk.Frame(win, bg=PANEL)
                parent.pack(fill="x", padx=16, pady=3)
                status = tk.StringVar(value="Configurada" if keyring.get_password("JARVIS", credential_name) or keyring.get_password("JARVIS", "api_key") else "Não configurada")
                tk.Label(parent, text="Groq — chave acima", bg=PANEL, fg=MUTED).pack(side="left")
                tk.Label(parent, textvariable=status, bg=PANEL, fg=TEXT).pack(side="left", padx=10)
            else:
                tk.Label(win, text=label, bg=PANEL, fg=TEXT).pack(anchor="w", padx=16, pady=(7, 2))
                row = tk.Frame(win, bg=PANEL)
                row.pack(fill="x", padx=16)
                entry = tk.Entry(row, width=58, show="*", bg="#09243a", fg=TEXT,
                                 insertbackground=TEXT, relief="flat")
                entry.pack(side="left", ipady=6)
                api_entries[service] = entry
                status = tk.StringVar(value="Configurada" if keyring.get_password("JARVIS", credential_name) else "Não configurada")
                tk.Label(row, textvariable=status, bg=PANEL, fg=MUTED).pack(side="left", padx=8)
            api_status[service] = status

        def test_api(service):
            entry = api_entries[service]
            label, credential_name = api_services[service]
            key = entry.get().strip() or keyring.get_password("JARVIS", credential_name) or ""
            if not key and service == "groq":
                key = keyring.get_password("JARVIS", "api_key") or ""
            if not key:
                api_status[service].set("Informe/salve a chave primeiro")
                return

            api_status[service].set("Testando conversa real…")
            def worker():
                try:
                    # A successful model-list request does not prove generation works.
                    # Send a tiny prompt through the exact chat endpoint used by ask().
                    probe = [{"role": "user", "content": "Responda apenas: OK"}]
                    if service == "groq":
                        model = str(self.config.get("model") or "").strip()
                        if not model:
                            raise ApiServiceError("Informe o identificador do modelo Groq nas configurações.")
                        response = groq_chat(
                            key, model, probe,
                            endpoint=self.config.get("endpoint") or "https://api.groq.com/openai/v1/chat/completions"
                        )
                    elif service == "gemini":
                        response = gemini_chat(key, probe)
                    elif service == "tavily":
                        response = tavily_search(key, "teste de conexão", max_results=1)
                    else:
                        response = brapi_quote(key, "PETR4")
                    if isinstance(response, str) and response.strip():
                        result = "Conversa real confirmada"
                    elif response:
                        result = "Conexão confirmada"
                    else:
                        raise ApiServiceError("O serviço respondeu, mas não retornou conteúdo.")
                except ApiServiceError as exc:
                    result = str(exc)[:360]
                except Exception as exc:
                    # Keep unexpected diagnostics useful without exposing secrets.
                    result = "Falha inesperada (" + type(exc).__name__ + "). Consulte o log local."
                self.root.after(0, lambda value=result, svc=service: api_status[svc].set(value))
            threading.Thread(target=worker, daemon=True).start()

        test_row = tk.Frame(win, bg=PANEL)
        test_row.pack(fill="x", padx=16, pady=8)
        for service in api_services:
            self.button(test_row, "TESTAR " + service.upper(),
                        lambda svc=service: test_api(svc), compact=True).pack(side="left", padx=3)

        speak_var = tk.BooleanVar(value=bool(self.config.get("speak_replies")))
        tk.Checkbutton(win, text="Ler respostas em voz alta (voz masculina pt-BR; requer internet)",
                       variable=speak_var, bg=PANEL, fg=TEXT, selectcolor=CARD,
                       activebackground=PANEL, activeforeground=TEXT).pack(anchor="w", padx=16, pady=10)
        tk.Label(win, text="As chaves são salvas no Gerenciador de Credenciais do Windows; nunca em settings.json.",
                 bg=PANEL, fg=MUTED, wraplength=700, justify="left").pack(anchor="w", padx=16, pady=6)

        def save():
            requested_mode = mode_var.get()
            if requested_mode != self.access.mode:
                label = "Modo Escola" if requested_mode == SCHOOL else "Modo Pessoal"
                if not messagebox.askyesno(
                    "Alterar perfil de acesso",
                    "Ativar " + label + "? O JARVIS continuará respeitando as permissões da conta e do Windows. "
                    "Essa opção não concede privilégios de administrador nem remove bloqueios da escola.",
                    parent=win
                ):
                    mode_var.set(self.access.mode)
                    return
                self.access.set_mode(requested_mode)
                self.config["access_mode"] = requested_mode
                self.access_mode_state.set("PERFIL: " + requested_mode.upper())
            for key, entry in fields.items():
                if key not in ("api_key",):
                    self.config[key] = entry.get().strip()
            for service, entry in api_entries.items():
                value = entry.get().strip()
                if value:
                    credential_name = api_services[service][1]
                    keyring.set_password("JARVIS", credential_name, value)
                    if service == "groq":
                        keyring.set_password("JARVIS", "api_key", value)
                # Empty fields preserve existing credentials; no accidental deletion.
            self.config["prefer_local"] = prefer_local_var.get()
            self.config["speak_replies"] = speak_var.get()
            self.save_config()
            self.location.set("Localização: " + (self.config["location_label"] or "não configurada"))
            configured = bool(keyring.get_password("JARVIS", "groq_key") or keyring.get_password("JARVIS", "api_key") or keyring.get_password("JARVIS", "gemini_key"))
            self.ai_state.set("IA: configurada" if configured else "IA: chave ausente")
            win.destroy()
            self.add("JARVIS", "Configurações e cofre de APIs salvos com segurança.")

        self.button(win, "SALVAR CHAVES E CONFIGURAÇÕES", save, accent=True).pack(pady=14, padx=16, fill="x")

        def clear_api_keys():
            if not messagebox.askyesno("Apagar credenciais", "Apagar Groq, Gemini, Tavily e brapi do Gerenciador de Credenciais?"):
                return
            for _service, (_label, credential_name) in api_services.items():
                try:
                    keyring.delete_password("JARVIS", credential_name)
                except Exception:
                    pass
            try:
                keyring.delete_password("JARVIS", "api_key")
            except Exception:
                pass
            self.config["api_key"] = ""
            self.ai_state.set("IA: chave ausente")
            win.destroy()
            self.add("JARVIS", "Credenciais de API apagadas do Gerenciador de Credenciais.")

        self.button(win, "APAGAR TODAS AS CHAVES", clear_api_keys).pack(pady=(0, 12), padx=16, fill="x")

    def tools(self):
        win = tk.Toplevel(self.root)
        win.title("Controle do computador")
        win.configure(bg=PANEL)
        tk.Label(win, text="Ações locais exigem confirmação quando aplicável.",
                 bg=PANEL, fg=CYAN).pack(padx=16, pady=12)
        actions = [
            ("Controle avançado do Windows", self.open_desktop_control),
            ("Abrir Calculadora", lambda: self.open_app("calc.exe", "Calculadora")),
            ("Abrir Visual Studio Code", self.open_vscode_dialog),
            ("Validar / testar projeto", self.project_task_dialog),
            ("Abrir Bloco de Notas", lambda: self.open_app("notepad.exe", "Bloco de Notas")),
            ("Abrir navegador", self.open_browser),
            ("Pesquisar na web", self.web_search),
            ("Criar projeto", self.new_project),
            ("Auditar pasta local", self.audit_local),
            ("Capturar tela", self.screen_capture),
            ("Capturar e ler texto (OCR)", self.capture_and_ocr),
            ("Memória local", self.manage_memory),
            ("Abrir pasta de projetos", self.open_projects_folder)
        ]
        for label, action in actions:
            self.button(win, label, action, compact=True).pack(fill="x", padx=16, pady=4)

    def open_desktop_control(self):
        if not self.require_access("desktop_control"):
            return
        if self.access.mode != PERSONAL:
            self.add("CONTROLE", "O controle avançado está disponível somente no perfil Pessoal.", True)
            return
        if not messagebox.askyesno(
            "Controle avançado do Windows",
            "O JARVIS poderá abrir programas escolhidos, manipular mouse/teclado, "
            "gerenciar processos e instalar pacotes após confirmações individuais. "
            "Ele não terá elevação administrativa nem poderá ignorar proteções do Windows. Continuar?"
        ):
            return
        DesktopControlWindow(
            self.root, self.require_access,
            lambda message: self.add("CONTROLE DO WINDOWS", message)
        )

    def extract_workspace_action(self, answer):
        """Extract a strictly structured project manifest from an AI response."""
        match = re.search(
            r"\[\[JARVIS_WORKSPACE_ACTION\]\](.*?)\[\[/JARVIS_WORKSPACE_ACTION\]\]",
            answer or "", flags=re.S
        )
        if not match:
            return None
        try:
            payload = json.loads(match.group(1).strip())
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict) or set(payload) != {"name", "files"}:
            return None
        return payload

    def apply_workspace_action(self, action):
        name = action.get("name", "projeto")
        from project_workspace import ROOT
        if not self.require_access("workspace_write", ROOT / name):
            return
        files = action.get("files", [])
        count = len(files) if isinstance(files, list) else 0
        message = (
            f"Preparei {count} arquivo(s) para o projeto {name}. "
            "Vou gravá-los somente na pasta de projetos do JARVIS; nenhum código será executado nesta etapa."
        )
        if self.voice_session_active:
            self._request_voice_confirmation("create_project", action, message)
            return
        if not messagebox.askyesno("Confirmar criação do projeto", message + "\nDeseja continuar?"):
            self.add("PROJETOS", "Criação cancelada; nenhum arquivo foi gravado.")
            return
        self._save_generated_project(action)

    def _save_generated_project(self, action):
        name = action.get("name", "projeto")
        from project_workspace import ROOT
        if not self.require_access("workspace_write", ROOT / name):
            return
        try:
            project_path, written = create_generated_project(name, action.get("files", []))
            self.add("PROJETOS", f"Projeto criado em {project_path} ({len(written)} arquivo(s)).")
            if self.voice_session_active and (project_path / "main.py").is_file():
                self._request_voice_confirmation(
                    "run_project_task", {"name": name, "task": "python_run_main"},
                    "O projeto foi salvo e contém main.py. Executá-lo agora? "
                    "O programa terá as permissões normais da sua conta do Windows; isso não é uma sandbox."
                )
                return
            if self.voice_session_active:
                self._request_voice_confirmation(
                    "open_vscode", str(project_path),
                    f"Projeto salvo. Deseja abrir {name} no Visual Studio Code?"
                )
                return
            if messagebox.askyesno("Abrir no VS Code",
                                   f"Projeto salvo. Deseja abrir '{name}' no Visual Studio Code?"):
                self._open_vscode_project(str(project_path))
        except Exception as exc:
            message = "Não foi possível criar o projeto: " + str(exc)
            self.add("PROJETOS", message, True)
            if self.voice_session_active:
                self.speak(message)
            else:
                messagebox.showerror("Projeto", str(exc))

    def _open_vscode_project(self, project_path):
        from pathlib import Path
        folder = Path(project_path).expanduser().resolve()
        if not self.require_access("launch_app", "Code.exe") or not self.require_access("workspace_open", folder):
            return
        try:
            open_in_vscode(folder)
            self.add("CONTROLE", f"VS Code aberto no projeto {folder.name}.")
        except Exception as exc:
            self.add("CONTROLE", f"Não consegui abrir o VS Code: {exc}", True)

    def open_vscode_dialog(self):
        from project_workspace import ROOT
        if not self.require_access("launch_app", "Code.exe") or not self.require_access("workspace_open", ROOT):
            return
        if not messagebox.askyesno(
            "Abrir Visual Studio Code",
            "Permitir que o JARVIS abra o VS Code na pasta de projetos?"
        ):
            return
        try:
            open_in_vscode()
            self.add("CONTROLE", "Visual Studio Code aberto na pasta de projetos.")
        except Exception as exc:
            messagebox.showerror("Visual Studio Code", str(exc))
            self.add("CONTROLE", str(exc), True)

    def try_vscode_command(self, prompt):
        text = prompt.strip()
        if not re.match(
            r"^(?:jarvis[, ]*)?(?:abra|abrir|abre|inicie|iniciar)\s+(?:o\s+)?(?:visual\s+studio\s+code|vs\s*code)$",
            text, re.I
        ):
            return False
        self.open_vscode_dialog()
        return True

    def try_project_task_command(self, prompt):
        match = re.match(
            r"^(?:jarvis[, ]*)?(analise|analisar|verifique|validar|teste|testar|rode|executar)\s+(flutter|dart|python)\s+(?:do\s+projeto\s+)?([A-Za-z0-9_-]{1,48})$",
            prompt.strip(), re.I
        )
        if not match:
            return False
        verb, language, name = match.groups()
        verb = verb.lower()
        language = language.lower()
        if language == "python" and verb in {"rode", "executar"}:
            task = "python_run_main"
        elif language == "python" and verb in {"teste", "testar"}:
            task = "python_tests"
        elif language == "flutter" and verb in {"teste", "testar", "rode", "executar"}:
            task = "flutter_test"
        elif language == "dart" and verb in {"teste", "testar", "rode", "executar"}:
            self.add("JARVIS", "Para Dart, use 'analise dart NOME'. A execução direta de Dart ainda não está habilitada.")
            return True
        elif language == "flutter":
            task = "flutter_analyze"
        elif language == "dart":
            task = "dart_analyze"
        else:
            task = "python_compile"
        self._confirm_and_run_project_task(name, task)
        return True

    def project_task_dialog(self):
        name = simpledialog.askstring("Validar projeto", "Nome da pasta do projeto:")
        if not name or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name):
            return
        kind = simpledialog.askstring(
            "Tipo de validação",
            "Digite: flutter (analisar), flutter-test, dart (analisar), python (compilar) ou python-test."
        )
        tasks = {
            "flutter": "flutter_analyze", "flutter-test": "flutter_test",
            "dart": "dart_analyze", "python": "python_compile",
            "python-test": "python_tests"
        }
        task = tasks.get((kind or "").strip().lower())
        if not task:
            messagebox.showinfo("Validação", "Tipo não reconhecido.")
            return
        self._confirm_and_run_project_task(name, task)

    def _confirm_and_run_project_task(self, name, task):
        from project_workspace import ROOT
        if not self.require_access("run_project_task", ROOT / name, task):
            return
        descriptions = {
            "flutter_analyze": "flutter analyze (análise estática)",
            "flutter_test": "flutter test (executa testes do projeto)",
            "dart_analyze": "dart analyze (análise estática)",
            "python_compile": "compilação sintática Python",
            "python_tests": "testes Python (executam código do projeto)",
            "python_run_main": "executar main.py do projeto"
        }
        description = descriptions.get(task)
        if not description:
            self.add("JARVIS", "Tarefa desconhecida; nada foi executado.", True)
            return
        warning = (
            " O código será executado com as permissões normais da sua conta do Windows; "
            "não é uma sandbox. Continue somente se confiar nos arquivos."
            if task in {"python_run_main", "flutter_test", "python_tests"} else ""
        )
        if self.voice_session_active:
            self._request_voice_confirmation(
                "run_project_task", {"name": name, "task": task},
                f"Confirma {description} em {name}?{warning}"
            )
            return
        if not messagebox.askyesno(
            "Confirmar validação",
            f"Executar {description} em '{name}'?{warning}\n"
            "O JARVIS não instalará dependências automaticamente."
        ):
            return
        self._start_project_task(name, task)

    def _start_project_task(self, name, task):
        from project_workspace import ROOT
        project_path = ROOT / name
        if not self.require_access("run_project_task", project_path, task):
            return
        self.status.set("VALIDANDO PROJETO")
        self.busy = True
        if self.voice_session_active:
            self.voice_resume_event.clear()
        threading.Thread(
            target=self._project_task_worker, args=(project_path, name, task),
            daemon=True
        ).start()

    def _project_task_worker(self, project_path, name, task):
        try:
            result = run_project_task(project_path, task, timeout=30 if task == "python_run_main" else 180)
            output = (result.stdout or "") + (result.stderr or "")
            if not output.strip():
                output = "O comando terminou sem saída."
            status = "SUCESSO" if result.returncode == 0 else f"ERRO (código {result.returncode})"
            message = f"{name}: {status}. " + output[:500].replace("\n", " ")
            self.root.after(0, lambda: self.add(
                "VALIDAÇÃO • " + status, f"{name}:\n{output[:12000]}", result.returncode != 0
            ))
            self.root.after(0, lambda: self.status.set("PRONTO"))
            self.root.after(0, lambda: setattr(self, "busy", False))
            if self.voice_session_active:
                self.root.after(0, lambda value=message: self.speak(value))
        except Exception as exc:
            message = "Falha na tarefa do projeto " + name + ": " + str(exc)
            self.root.after(0, lambda: self.add("VALIDAÇÃO • ERRO", message, True))
            self.root.after(0, lambda: self.status.set("ERRO"))
            self.root.after(0, lambda: setattr(self, "busy", False))
            if self.voice_session_active:
                self.root.after(0, lambda value=message: self.speak(value))

    def open_app(self, exe, label):
        if not self.require_access("launch_app", exe):
            return
        if not messagebox.askyesno("Autorizar ação", f"Permitir abrir {label}?"):
            return
        try:
            subprocess.Popen([exe], shell=False)
            self.add("CONTROLE", label + " aberto.")
        except Exception as exc:
            messagebox.showerror("Controle", str(exc))

    def try_reminder_command(self, prompt):
        parsed = parse_reminder(prompt)
        if not parsed:
            return False
        title, when = parsed
        if when <= datetime.now():
            self.add("JARVIS", "Esse horário já passou. Informe um horário futuro.")
            return True
        notify_time = when - timedelta(minutes=10)
        if not messagebox.askyesno(
            "Confirmar lembrete",
            f"Compromisso: {title}\nHorário: {when.strftime('%d/%m/%Y às %H:%M')}\n\n"
            f"Vou avisar às {notify_time.strftime('%H:%M')}, exatamente 10 minutos antes. Confirmar?"
        ):
            self.add("JARVIS", "Lembrete não criado.")
            return True
        self.reminders.add(title, when)
        self.add("JARVIS", f"Lembrete salvo: {title}, às {when.strftime('%d/%m/%Y %H:%M')}. "
                           "Vou notificar 10 minutos antes. O JARVIS precisa estar aberto no Windows.")
        return True

    def _check_reminders(self):
        for item in self.reminders.due():
            event_time = datetime.fromisoformat(item["when"])
            body = f"{item.get('title', 'Compromisso')} — às {event_time.strftime('%H:%M')}"
            if Notification is not None:
                try:
                    toast = Notification(app_id="JARVIS", title="Lembrete do JARVIS", msg=body, duration="long")
                    if audio is not None:
                        toast.set_audio(audio.Default, loop=False)
                    toast.show()
                    self.add("LEMBRETE", body)
                    continue
                except Exception:
                    pass
            self.root.after(0, lambda b=body: messagebox.showinfo("Lembrete do JARVIS", b))
            self.add("LEMBRETE", body)

    def open_reminders(self):
        win = tk.Toplevel(self.root)
        win.title("Lembretes do JARVIS")
        win.configure(bg=PANEL)
        win.geometry("520x420")
        tk.Label(win, text="COMPROMISSOS AGENDADOS", bg=PANEL, fg=CYAN,
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=16, pady=14)
        frame = tk.Frame(win, bg=PANEL)
        frame.pack(fill="both", expand=True, padx=16)
        items = self.reminders.upcoming(30)
        if not items:
            tk.Label(frame, text="Nenhum compromisso futuro.", bg=PANEL, fg=MUTED).pack(anchor="w")
        for item in items:
            when = datetime.fromisoformat(item["when"])
            row = tk.Frame(frame, bg=CARD, padx=10, pady=8)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=f"{when.strftime('%d/%m/%Y %H:%M')}  •  {item['title']}",
                     bg=CARD, fg=TEXT, anchor="w").pack(side="left", fill="x", expand=True)
            tk.Button(row, text="Cancelar", command=lambda rid=item["id"], w=row: self._cancel_reminder(rid, w),
                      bg="#512331", fg=TEXT, relief="flat").pack(side="right")
        tk.Label(win, text="Todos os avisos são programados para 10 minutos antes.\n"
                          "No EXE, mantenha o JARVIS aberto para o monitor de lembretes funcionar.",
                 bg=PANEL, fg=MUTED, justify="left").pack(anchor="w", padx=16, pady=12)

    def _cancel_reminder(self, reminder_id, row):
        if self.reminders.cancel(reminder_id):
            row.destroy()
            self.add("LEMBRETE", "Compromisso cancelado.")

    def try_browser_command(self, prompt):
        """Handle explicit, low-risk open/search requests in the JARVIS browser."""
        text = prompt.strip()
        video = re.match(r"^(?:jarvis[, ]*)?(?:abra|abrir|abre|mostre|mostrar)\s+(?:um\s+)?(?:vídeo|video)\s+(?:sobre\s+|de\s+|do\s+|da\s+)?(.+)$", text, re.I)
        if video:
            query = video.group(1).strip(" .!?")
            self.open_internal_url("https://www.youtube.com/results?search_query=" + quote_plus(query), "VÍDEO")
            self.add("JARVIS", "Encontrei a pesquisa de vídeos no YouTube. O resultado será exibido na janela interna; escolha o vídeo que deseja reproduzir.")
            return True
        site = re.match(r"^(?:jarvis[, ]*)?(?:abra|abrir|abre|acesse|acessar)\s+(?:o\s+)?(?:site\s+)?(https?://\S+|[\w.-]+\.[a-z]{2,}(?:/\S*)?)$", text, re.I)
        if site:
            self.open_internal_url(site.group(1), "NAVEGADOR")
            return True
        if re.match(r"^(?:jarvis[, ]*)?(?:abra|abrir|abre)\s+(?:o\s+)?(?:youtube|you tube)$", text, re.I):
            self.open_internal_url("https://www.youtube.com", "VÍDEO")
            return True
        search = re.match(r"^(?:jarvis[, ]*)?(?:pesquise|pesquisar|procure|buscar)\s+(?:na internet\s+)?(.+)$", text, re.I)
        weather = re.match(r"^(?:jarvis[, ]*)?(?:qual|como está|como esta|me diga)\s+(?:o\s+)?(?:clima|tempo|previsão do tempo|previsao do tempo)(?:\s+(?:em|de|para)\s+(.+))?$", text, re.I)
        query = search.group(1).strip() if search else ("clima e previsão atual " + (weather.group(1) or "").strip() if weather else "")
        if query:
            tavily_key = keyring.get_password("JARVIS", "tavily_key") or ""
            if tavily_key:
                self.add("PESQUISA", "Consultando a web com Tavily…")
                threading.Thread(target=self._run_tavily_search, args=(query, tavily_key), daemon=True).start()
            else:
                self.open_internal_url("https://www.google.com/search?q=" + quote_plus(query), "PESQUISA")
                self.add("JARVIS", "Tavily não configurada. Abri a pesquisa do Google no navegador interno.")
            return True
        return False

    def _run_tavily_search(self, query, api_key):
        try:
            data = tavily_search(api_key, query, max_results=5)
            lines = [data.get("answer") or "A pesquisa retornou estes resultados:", ""]
            for item in data["results"]:
                lines.extend([item["title"], item["content"], item["url"], ""])
            rendered = "\n".join(lines)[:6500]
            self.root.after(0, lambda value=rendered: self.add("PESQUISA • TAVILY", value))
        except Exception as exc:
            message = str(exc)
            self.root.after(0, lambda value=message: self.add("PESQUISA • ERRO", value, True))

    def open_internal_url(self, url, label="NAVEGADOR"):
        if not self.require_access("browser"):
            return
        try:
            if self.internal_browser is None or self.internal_browser.window is None:
                self.internal_browser = InternalBrowser(self.root, url)
            else:
                self.internal_browser.navigate(url)
            self.add(label, "Página solicitada na janela do navegador interno do JARVIS.")
        except Exception as exc:
            messagebox.showerror("Navegador JARVIS", str(exc))

    def open_browser(self):
        if messagebox.askyesno("Navegador JARVIS", "Abrir o navegador dentro do JARVIS?"):
            self.open_internal_url("https://www.google.com")

    def web_search(self):
        query = simpledialog.askstring("Pesquisa na web", "O que deseja pesquisar?")
        if query and messagebox.askyesno("Confirmar pesquisa", "Pesquisar dentro do JARVIS: " + query + "?"):
            self.open_internal_url("https://www.google.com/search?q=" + quote_plus(query), "PESQUISA")

    def open_video(self):
        query = simpledialog.askstring("Vídeo", "Qual vídeo deseja assistir?")
        if query and messagebox.askyesno("Abrir vídeo", "Pesquisar este vídeo no YouTube dentro do JARVIS?\n" + query):
            self.open_internal_url("https://www.youtube.com/results?search_query=" + quote_plus(query), "VÍDEO")

    def new_project(self):
        from project_workspace import ROOT
        name = simpledialog.askstring("Novo projeto", "Nome do projeto (letras, números, _ ou -):")
        if not name:
            return
        if not self.require_access("workspace_write", ROOT / name):
            return
        if not messagebox.askyesno("Criar projeto", "Criar a pasta do projeto '" + name + "' em " + str(ROOT) + "?"):
            return
        try:
            path = create_project(name)
            self.add("PROJETOS", f"Pasta criada: {path}. Arquivos não são executados automaticamente.")
            if messagebox.askyesno("Projeto criado", "Deseja criar um arquivo inicial?"):
                filename = simpledialog.askstring("Arquivo", "Nome do arquivo (ex.: index.html):")
                if filename:
                    content = simpledialog.askstring("Conteúdo", "Conteúdo inicial do arquivo:")
                    if content is not None:
                        target = write_project_file(name, filename, content)
                        self.add("PROJETOS", f"Arquivo salvo: {target}")
        except Exception as exc:
            messagebox.showerror("Projeto", str(exc))

    def audit_local(self):
        folder = filedialog.askdirectory(title="Selecione uma pasta sua/autorizada")
        if not folder:
            return
        if not self.require_access("audit_folder", folder):
            return
        if not messagebox.askyesno("Confirmar escopo", "Confirma que esta pasta é sua ou que você tem autorização para auditá-la?"):
            return
        try:
            findings = audit_folder(folder)
            self.add("AUDITORIA", f"{len(findings)} ocorrência(s) para revisão manual. Isso não comprova vulnerabilidade.")
            for item in findings[:40]:
                self.add("ACHADO", f"{item['file']}:{item['line']} — {item['pattern']}")
        except Exception as exc:
            messagebox.showerror("Auditoria", str(exc))

    def open_security_lab(self):
        SecurityLab(self.root, on_report=lambda mode, report: self.add(mode, report))
        self.monitor_open = True
        self.security_state.set("Defesa: configure um log para monitorar")
        self.add("SECURITY LAB", "Painel aberto. O monitor só funciona após conectar um log do seu próprio projeto.")

    def open_hologram_lab(self):
        HologramLab(self.root)
        self.add("HOLOGRAM LAB", "Laboratório 3D aberto. A câmera fica desligada até ativação manual.")

    def open_money_lab(self):
        token = keyring.get_password("JARVIS", "brapi_key") or ""
        MoneyLab(self.root, api_key=token)
        self.add("JARVIS MONEY", "Painel de análise aberto. Consulta brapi disponível quando o token estiver configurado.")

    def drive(self):
        destination = simpledialog.askstring("JARVIS DRIVE", "Destino para abrir no mapa:")
        if not destination:
            return
        if messagebox.askyesno("Abrir navegação", f"Abrir rota até {destination} no navegador?"):
            url = "https://www.google.com/maps/dir/?api=1&destination=" + quote_plus(destination)
            self.open_internal_url(url, "JARVIS DRIVE")
            self.add("JARVIS DRIVE", "Rota aberta no navegador interno. O JARVIS não controla o veículo nem confirma sua localização atual.")

    def open_projects_folder(self):
        from project_workspace import ROOT
        if not self.require_access("workspace_open", ROOT):
            return
        ROOT.mkdir(parents=True, exist_ok=True)
        if messagebox.askyesno("Abrir projetos", f"Abrir a pasta local?\n{ROOT}"):
            try:
                os.startfile(str(ROOT))
                self.add("ARQUIVOS", f"Pasta aberta: {ROOT}")
            except Exception as exc:
                messagebox.showerror("Arquivos", str(exc))

    def screen_capture(self):
        if not self.require_access("capture_screen"):
            return
        if not messagebox.askyesno("Captura de tela", "Autoriza capturar a tela atual?"):
            return
        destination = filedialog.asksaveasfilename(defaultextension=".png",
                                                   filetypes=[("PNG", "*.png")])
        if not destination:
            return
        try:
            capture_screen(destination)
            self.add("VISÃO", f"Captura salva em {destination}.")
        except Exception as exc:
            messagebox.showerror("Captura", str(exc))


    def try_memory_command(self, prompt):
        text = prompt.strip()
        remember = re.match(r"^(?:jarvis[, ]*)?(?:lembre(?:-se)?(?: de)?|guarde(?: que)?|memorize(?: que)?)\s+(.+)$", text, re.I)
        if remember:
            fact = remember.group(1).strip().rstrip(".!?")
            try:
                saved = self.memory.remember(fact)
                self.add("MEMÓRIA LOCAL", "Lembrei: " + saved)
            except Exception as exc:
                self.add("MEMÓRIA LOCAL • ERRO", str(exc), True)
            return True
        if re.search(r"\b(o que você lembra|o que voce lembra|minhas memórias|minhas memorias|listar memórias|listar memorias)\b", text, re.I):
            try:
                items = self.memory.list()
            except Exception as exc:
                self.add("MEMÓRIA LOCAL • ERRO", "Não foi possível abrir a memória protegida. " + str(exc), True)
                return True
            if not items:
                self.add("MEMÓRIA LOCAL", "Ainda não há fatos salvos.")
            else:
                self.add("MEMÓRIA LOCAL", "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1)))
            return True
        if re.search(r"\b(esqueça tudo|esqueca tudo|apague minhas memórias|apague minhas memorias|limpe a memória|limpe a memoria)\b", text, re.I):
            if messagebox.askyesno("Apagar memória local", "Apagar todos os fatos salvos neste computador?"):
                try:
                    count = self.memory.forget()
                    self.add("MEMÓRIA LOCAL", f"{count} fato(s) apagado(s).")
                except Exception as exc:
                    self.add("MEMÓRIA LOCAL • ERRO", "A memória não foi apagada. " + str(exc), True)
            else:
                self.add("MEMÓRIA LOCAL", "Nenhuma memória foi apagada.")
            return True
        return False

    def manage_memory(self):
        win = tk.Toplevel(self.root)
        win.title("Memória local — JARVIS")
        win.configure(bg=PANEL)
        win.geometry("680x600")
        tk.Label(win, text="FATOS SALVOS NESTE COMPUTADOR", bg=PANEL, fg=CYAN,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=12)
        listing = tk.Listbox(win, bg="#041321", fg=TEXT, selectbackground="#075d85",
                             relief="flat", font=("Segoe UI", 10), height=15)
        listing.pack(fill="both", expand=True, padx=14, pady=6)
        status = tk.Label(win, text="", bg=PANEL, fg=MUTED, wraplength=620, justify="left")
        status.pack(anchor="w", padx=14, pady=(0, 6))
        state = {"available": False}
        remove_button = None
        clear_button = None
        backup_button = None
        restore_button = None

        def refresh():
            listing.delete(0, "end")
            try:
                items = self.memory.list()
            except Exception as exc:
                state["available"] = False
                listing.insert("end", "Não foi possível abrir a memória protegida.")
                status.configure(text=str(exc), fg=RED)
            else:
                state["available"] = True
                for item in items:
                    listing.insert("end", item)
                status.configure(
                    text="Protegida com DPAPI do Windows • vinculada à conta atual • sem sincronização.",
                    fg=GREEN
                )
            button_state = "normal" if state["available"] else "disabled"
            for button in (remove_button, clear_button, backup_button):
                if button is not None:
                    button.configure(state=button_state)
            if restore_button is not None:
                # Recovery remains available when the active memory file is unreadable.
                restore_button.configure(state="normal")

        def remove_selected():
            if not state["available"]:
                return
            selected = listing.curselection()
            if not selected:
                messagebox.showinfo("Memória", "Selecione um fato para apagar.", parent=win)
                return
            try:
                self.memory.forget(selected[0] + 1)
            except Exception as exc:
                messagebox.showerror("Memória", str(exc), parent=win)
            refresh()

        def clear_all():
            if not state["available"]:
                return
            if messagebox.askyesno("Apagar memória", "Apagar todos os fatos locais?", parent=win):
                try:
                    self.memory.forget()
                except Exception as exc:
                    messagebox.showerror("Memória", str(exc), parent=win)
                refresh()

        def create_memory_backup():
            if not state["available"]:
                return
            destination = filedialog.asksaveasfilename(
                parent=win,
                title="Salvar backup criptografado da memória",
                defaultextension=".jmbak",
                filetypes=[("Backup criptografado JARVIS", "*.jmbak")],
                confirmoverwrite=False,
            )
            if not destination:
                return
            destination_path = Path(destination)
            overwrite = destination_path.exists()
            if overwrite and not messagebox.askyesno(
                "Substituir backup",
                "Já existe um arquivo nesse destino. Deseja substituí-lo?",
                parent=win,
            ):
                return
            if not messagebox.askyesno(
                "Confirmar backup criptografado",
                "O JARVIS salvará uma cópia criptografada da memória neste caminho:\n\n"
                + str(destination_path)
                + "\n\nO arquivo só poderá ser aberto pela mesma conta/perfil do Windows "
                  "que o criou. Deseja continuar?",
                parent=win,
            ):
                return
            try:
                saved = self.memory.create_backup(destination_path, overwrite=overwrite)
            except Exception as exc:
                messagebox.showerror("Backup da memória", str(exc), parent=win)
                return
            status.configure(
                text=f"Backup criptografado criado: {saved}. Ele é vinculado à conta atual do Windows.",
                fg=GREEN,
            )
            self.add("MEMÓRIA LOCAL", "Backup criptografado criado. Nenhum fato foi exportado em texto puro.")

        def restore_memory_backup():
            source = filedialog.askopenfilename(
                parent=win,
                title="Selecionar backup criptografado do JARVIS",
                filetypes=[("Backup criptografado JARVIS", "*.jmbak"), ("Todos os arquivos", "*.*")],
            )
            if not source:
                return
            if not messagebox.askyesno(
                "Confirmar restauração da memória",
                "Restaurar este backup substituirá todos os fatos atuais.\n\n"
                "Antes da troca, o JARVIS tentará criar uma cópia criptografada do estado atual. "
                "Se a memória estiver ilegível, ele preservará o arquivo original sob proteção DPAPI. "
                "Se a preservação ou a validação falhar, a restauração será cancelada e o arquivo "
                "existente será preservado.\n\n"
                "O backup só pode ser aberto pela mesma conta/perfil do Windows que o criou.\n\n"
                "Arquivo selecionado:\n" + source + "\n\nDeseja restaurar?",
                parent=win,
            ):
                return
            try:
                rollback = self.memory.restore_backup(source)
            except Exception as exc:
                messagebox.showerror("Restauração da memória", str(exc), parent=win)
                return
            refresh()
            if rollback is not None:
                rollback_kind = (
                    "cópia protegida do arquivo anterior"
                    if str(rollback).endswith(".jmor")
                    else "backup criptografado do estado anterior"
                )
                status.configure(
                    text=f"Memória restaurada. {rollback_kind}: {rollback}",
                    fg=GREEN,
                )
            else:
                status.configure(text="Memória restaurada. Não havia um arquivo anterior para preservar.", fg=GREEN)
            self.add("MEMÓRIA LOCAL", "Backup validado e restaurado após confirmação explícita.")

        actions = tk.Frame(win, bg=PANEL)
        actions.pack(fill="x", padx=14, pady=8)
        remove_button = self.button(actions, "APAGAR SELECIONADO", remove_selected, compact=True)
        remove_button.pack(side="left", padx=3)
        clear_button = self.button(actions, "APAGAR TUDO", clear_all, compact=True)
        clear_button.pack(side="left", padx=3)

        backup_actions = tk.Frame(win, bg=PANEL)
        backup_actions.pack(fill="x", padx=14, pady=(0, 10))
        backup_button = self.button(
            backup_actions, "CRIAR BACKUP CRIPTOGRAFADO", create_memory_backup, compact=True
        )
        backup_button.pack(side="left", padx=3)
        restore_button = self.button(
            backup_actions, "RESTAURAR BACKUP", restore_memory_backup, compact=True
        )
        restore_button.pack(side="left", padx=3)

        tk.Label(
            win,
            text="A memória guarda fatos solicitados explicitamente. Backups usam DPAPI e só são "
                 "restauráveis pela mesma conta/perfil do Windows; não servem para migrar para outro PC.",
            bg=PANEL, fg=MUTED, wraplength=620, justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 12))
        refresh()

    def capture_and_ocr(self):
        if not self.require_access("capture_screen"):
            return
        if not messagebox.askyesno("Visão e OCR", "Autoriza capturar a tela atual e extrair texto localmente?"):
            return
        source = filedialog.asksaveasfilename(
            title="Salvar captura para OCR", defaultextension=".png",
            filetypes=[("Imagem PNG", "*.png")])
        if not source:
            return
        try:
            capture_screen(source)
            extracted = read_screen_text(source).strip()
            if not extracted:
                self.add("VISÃO / OCR", "A captura foi feita, mas nenhum texto legível foi encontrado.")
                return
            self.add("VISÃO / OCR", extracted[:6000])
            self.history.append({"role": "user", "content": "Texto extraído da captura de tela autorizada (OCR local):\n" + extracted[:6000]})
            self.agent_var.set("Visão")
        except Exception as exc:
            messagebox.showerror("Visão / OCR", str(exc))

    def close(self):
        self.voice_stop_event.set()
        self.voice_resume_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    JarvisApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
