"""Local productivity hub for JARVIS EXE.

Notes and tasks are stored locally. Clipboard history is session-only and is
captured only when the user presses the capture button; no background polling.
"""
import ast
import json
import math
import operator
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk


_ALLOWED_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def calculate_expression(expression):
    """Evaluate basic arithmetic using a strict AST allow-list; never eval()."""
    tree = ast.parse(str(expression), mode="eval")

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY:
            return _ALLOWED_UNARY[type(node.op)](visit(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINARY:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 8:
                raise ValueError("Expoente limitado a 8.")
            result = _ALLOWED_BINARY[type(node.op)](left, right)
            if not math.isfinite(float(result)) or abs(result) > 1e12:
                raise ValueError("Resultado fora do limite permitido.")
            return result
        raise ValueError("Use apenas números e operações +, -, *, /, //, %, ** e parênteses.")

    result = visit(tree)
    if not math.isfinite(float(result)):
        raise ValueError("Resultado inválido.")
    return result


class ProductivityHub:
    def __init__(self, root, data_path, on_status=None):
        self.root = root
        self.data_path = Path(data_path)
        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        self.on_status = on_status or (lambda _message: None)
        self.data = self._load()
        self.clipboard_items = []
        self.timer_job = None
        self.remaining = 25 * 60
        self.timer_running = False
        self.window = tk.Toplevel(root)
        self.window.title("JARVIS • Ferramentas de produtividade")
        self.window.geometry("760x590")
        self.window.minsize(620, 470)
        self.window.configure(bg="#061625")
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self._close)
        self._build()

    def _load(self):
        try:
            value = json.loads(self.data_path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                value.setdefault("notes", [])
                value.setdefault("tasks", [])
                return value
        except Exception:
            pass
        return {"notes": [], "tasks": []}

    def _save(self):
        temp = self.data_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.data_path)

    def _build(self):
        style = ttk.Style(self.window)
        style.configure("Productivity.TNotebook", background="#061625", borderwidth=0)
        style.configure("Productivity.TNotebook.Tab", padding=(12, 8))
        heading = tk.Label(self.window, text="CENTRAL DE PRODUTIVIDADE",
                           bg="#061625", fg="#39d9ff",
                           font=("Segoe UI", 15, "bold"))
        heading.pack(anchor="w", padx=16, pady=(14, 8))
        self.tabs = ttk.Notebook(self.window, style="Productivity.TNotebook")
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self._build_notes_tab()
        self._build_tasks_tab()
        self._build_focus_tab()
        self._build_calculator_tab()
        self._build_clipboard_tab()

    def select_tab(self, name):
        labels = ["Notas", "Tarefas", "Foco", "Calculadora", "Copiados"]
        if name in labels:
            self.tabs.select(labels.index(name))

    def _tab(self, name):
        frame = tk.Frame(self.tabs, bg="#071827", padx=14, pady=14)
        self.tabs.add(frame, text=name)
        return frame

    def _build_notes_tab(self):
        tab = self._tab("Notas")
        tk.Label(tab, text="Anotações rápidas salvas neste computador",
                 bg="#071827", fg="#eaf8ff").pack(anchor="w")
        self.note_list = tk.Listbox(tab, bg="#041321", fg="#eaf8ff",
                                    selectbackground="#075d85", height=8)
        self.note_list.pack(fill="both", expand=True, pady=8)
        self.note_editor = tk.Text(tab, height=6, bg="#041321", fg="#eaf8ff",
                                   insertbackground="#eaf8ff", wrap="word", relief="flat")
        self.note_editor.pack(fill="both", expand=True, pady=(0, 8))
        row = tk.Frame(tab, bg="#071827")
        row.pack(fill="x")
        self._button(row, "SALVAR NOTA", self._save_note).pack(side="left", padx=(0, 6))
        self._button(row, "ABRIR SELECIONADA", self._open_note).pack(side="left", padx=6)
        self._button(row, "APAGAR", self._delete_note).pack(side="left", padx=6)
        self._refresh_notes()

    def _refresh_notes(self):
        self.note_list.delete(0, "end")
        for note in self.data.get("notes", []):
            title = note.get("text", "").strip().splitlines()[0][:54] or "Nota sem título"
            self.note_list.insert("end", f"{note.get('created', '')} • {title}")

    def _save_note(self):
        content = self.note_editor.get("1.0", "end").strip()
        if not content:
            messagebox.showinfo("Notas", "Escreva algo antes de salvar.", parent=self.window)
            return
        self.data.setdefault("notes", []).insert(0, {
            "created": datetime.now().strftime("%d/%m %H:%M"),
            "text": content[:12000]
        })
        self.data["notes"] = self.data["notes"][:100]
        self._save()
        self._refresh_notes()
        self.note_editor.delete("1.0", "end")
        self.on_status("Nota salva localmente.")

    def _open_note(self):
        selected = self.note_list.curselection()
        if not selected:
            return
        note = self.data["notes"][selected[0]]
        self.note_editor.delete("1.0", "end")
        self.note_editor.insert("1.0", note.get("text", ""))

    def _delete_note(self):
        selected = self.note_list.curselection()
        if not selected:
            return
        if not messagebox.askyesno("Apagar nota", "Apagar a nota selecionada?", parent=self.window):
            return
        del self.data["notes"][selected[0]]
        self._save()
        self._refresh_notes()
        self.on_status("Nota apagada.")

    def _build_tasks_tab(self):
        tab = self._tab("Tarefas")
        tk.Label(tab, text="Lista simples de tarefas; clique duas vezes para concluir/reabrir.",
                 bg="#071827", fg="#eaf8ff").pack(anchor="w")
        row = tk.Frame(tab, bg="#071827")
        row.pack(fill="x", pady=8)
        self.task_entry = tk.Entry(row, bg="#041321", fg="#eaf8ff",
                                   insertbackground="#eaf8ff", relief="flat")
        self.task_entry.pack(side="left", fill="x", expand=True, ipady=8)
        self._button(row, "ADICIONAR", self._add_task).pack(side="left", padx=(8, 0))
        self.task_list = tk.Listbox(tab, bg="#041321", fg="#eaf8ff",
                                    selectbackground="#075d85", height=14)
        self.task_list.pack(fill="both", expand=True, pady=8)
        self.task_list.bind("<Double-Button-1>", lambda _event: self._toggle_task())
        actions = tk.Frame(tab, bg="#071827")
        actions.pack(fill="x")
        self._button(actions, "CONCLUIR / REABRIR", self._toggle_task).pack(side="left")
        self._button(actions, "REMOVER", self._delete_task).pack(side="left", padx=8)
        self._refresh_tasks()

    def _refresh_tasks(self):
        self.task_list.delete(0, "end")
        for task in self.data.get("tasks", []):
            mark = "✓" if task.get("done") else "○"
            self.task_list.insert("end", f"{mark}  {task.get('text', '')}")

    def _add_task(self):
        value = self.task_entry.get().strip()
        if not value:
            return
        self.data.setdefault("tasks", []).append({
            "text": value[:300], "done": False,
            "created": datetime.now().isoformat(timespec="minutes")
        })
        self._save()
        self.task_entry.delete(0, "end")
        self._refresh_tasks()
        self.on_status("Tarefa adicionada.")

    def _toggle_task(self):
        selected = self.task_list.curselection()
        if not selected:
            return
        task = self.data["tasks"][selected[0]]
        task["done"] = not bool(task.get("done"))
        self._save()
        self._refresh_tasks()
        self.task_list.selection_set(selected[0])

    def _delete_task(self):
        selected = self.task_list.curselection()
        if not selected:
            return
        if not messagebox.askyesno("Remover tarefa", "Remover a tarefa selecionada?", parent=self.window):
            return
        del self.data["tasks"][selected[0]]
        self._save()
        self._refresh_tasks()

    def _build_focus_tab(self):
        tab = self._tab("Foco")
        tk.Label(tab, text="Sessão de foco e pausa — o JARVIS precisa permanecer aberto.",
                 bg="#071827", fg="#eaf8ff").pack(anchor="w")
        self.timer_label = tk.Label(tab, text="25:00", bg="#071827", fg="#39d9ff",
                                    font=("Segoe UI", 42, "bold"))
        self.timer_label.pack(pady=30)
        row = tk.Frame(tab, bg="#071827")
        row.pack()
        self._button(row, "INICIAR / PAUSAR", self._toggle_timer).pack(side="left", padx=5)
        self._button(row, "FOCO 25 MIN", lambda: self._reset_timer(25)).pack(side="left", padx=5)
        self._button(row, "PAUSA 5 MIN", lambda: self._reset_timer(5)).pack(side="left", padx=5)
        self.focus_status = tk.Label(tab, text="Pronto para começar.", bg="#071827", fg="#82a9bf")
        self.focus_status.pack(pady=12)

    def _reset_timer(self, minutes):
        self._stop_timer()
        self.remaining = minutes * 60
        self._render_timer()
        self.focus_status.configure(text="Temporizador reiniciado.")

    def _toggle_timer(self):
        if self.timer_running:
            self._stop_timer()
            self.focus_status.configure(text="Temporizador pausado.")
            return
        self.timer_running = True
        self.focus_status.configure(text="Sessão em andamento.")
        self._tick_timer()

    def _tick_timer(self):
        self._render_timer()
        if not self.timer_running:
            return
        if self.remaining <= 0:
            self.timer_running = False
            self.focus_status.configure(text="Tempo concluído. Faça uma pausa se desejar.")
            self.on_status("Sua sessão de foco terminou.")
            try:
                self.window.bell()
            except tk.TclError:
                pass
            return
        self.remaining -= 1
        self.timer_job = self.window.after(1000, self._tick_timer)

    def _render_timer(self):
        minutes, seconds = divmod(max(0, self.remaining), 60)
        self.timer_label.configure(text=f"{minutes:02d}:{seconds:02d}")

    def _stop_timer(self):
        self.timer_running = False
        if self.timer_job is not None:
            try:
                self.window.after_cancel(self.timer_job)
            except tk.TclError:
                pass
            self.timer_job = None

    def _build_calculator_tab(self):
        tab = self._tab("Calculadora")
        tk.Label(tab, text="Operações básicas e parênteses; cálculo local, sem IA.",
                 bg="#071827", fg="#eaf8ff").pack(anchor="w")
        self.calc_entry = tk.Entry(tab, bg="#041321", fg="#eaf8ff",
                                   insertbackground="#eaf8ff", font=("Segoe UI", 18),
                                   relief="flat")
        self.calc_entry.pack(fill="x", pady=18, ipady=10)
        self.calc_entry.bind("<Return>", lambda _event: self._calculate())
        self.calc_result = tk.Label(tab, text="Resultado: —", bg="#071827",
                                    fg="#39d9ff", font=("Segoe UI", 18, "bold"))
        self.calc_result.pack(anchor="w", pady=8)
        self._button(tab, "CALCULAR", self._calculate).pack(anchor="w", pady=8)

    def _calculate(self):
        try:
            result = calculate_expression(self.calc_entry.get())
            self.calc_result.configure(text=f"Resultado: {result:g}")
        except Exception as exc:
            self.calc_result.configure(text="Expressão inválida")
            messagebox.showwarning("Calculadora", str(exc), parent=self.window)

    def _build_clipboard_tab(self):
        tab = self._tab("Copiados")
        tk.Label(tab, text="O histórico é manual e temporário: nada é monitorado em segundo plano.",
                 bg="#071827", fg="#eaf8ff", wraplength=620, justify="left").pack(anchor="w")
        row = tk.Frame(tab, bg="#071827")
        row.pack(fill="x", pady=8)
        self._button(row, "CAPTURAR ÁREA DE TRANSFERÊNCIA", self._capture_clipboard).pack(side="left")
        self._button(row, "LIMPAR HISTÓRICO", self._clear_clipboard).pack(side="left", padx=8)
        self.clipboard_list = tk.Listbox(tab, bg="#041321", fg="#eaf8ff",
                                         selectbackground="#075d85", height=10)
        self.clipboard_list.pack(fill="both", expand=True, pady=8)
        self.clipboard_list.bind("<<ListboxSelect>>", self._show_clipboard_item)
        self.clipboard_preview = tk.Text(tab, height=5, bg="#041321", fg="#eaf8ff",
                                         wrap="word", relief="flat")
        self.clipboard_preview.pack(fill="both", expand=True, pady=(0, 8))
        self._button(tab, "COPIAR ITEM SELECIONADO", self._copy_clipboard_item).pack(anchor="w")

    def _capture_clipboard(self):
        try:
            value = self.window.clipboard_get().strip()
        except tk.TclError:
            messagebox.showinfo("Copiados", "A área de transferência não contém texto.", parent=self.window)
            return
        if not value:
            return
        if not self.clipboard_items or self.clipboard_items[0] != value:
            self.clipboard_items.insert(0, value[:4000])
        self.clipboard_items = self.clipboard_items[:25]
        self.clipboard_list.delete(0, "end")
        for item in self.clipboard_items:
            self.clipboard_list.insert("end", item[:70].replace("\n", " ") or "(vazio)")
        self.clipboard_list.selection_set(0)
        self._show_clipboard_item()

    def _show_clipboard_item(self, _event=None):
        selected = self.clipboard_list.curselection()
        if not selected:
            return
        value = self.clipboard_items[selected[0]]
        self.clipboard_preview.delete("1.0", "end")
        self.clipboard_preview.insert("1.0", value)

    def _copy_clipboard_item(self):
        selected = self.clipboard_list.curselection()
        if not selected:
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(self.clipboard_items[selected[0]])
        self.on_status("Texto copiado novamente para a área de transferência.")

    def _clear_clipboard(self):
        self.clipboard_items.clear()
        self.clipboard_list.delete(0, "end")
        self.clipboard_preview.delete("1.0", "end")

    def _button(self, parent, label, command):
        return tk.Button(parent, text=label, command=command, cursor="hand2",
                         bg="#0b3854", fg="#eaf8ff", activebackground="#14506d",
                         activeforeground="white", relief="flat", padx=10, pady=8,
                         font=("Segoe UI", 9, "bold"))

    def _close(self):
        self._stop_timer()
        self.window.destroy()
