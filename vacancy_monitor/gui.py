"""Окно программы: выбор должностей и городов, ключ SuperJob, запуск сбора
и открытие результатов. Сбор идёт в отдельном потоке, окно не зависает."""
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .workbook import WorkbookLocked, create_template, read_settings_rows, set_enabled

PROGRESS = re.compile(r"\[(\d+)/(\d+)\]")


class QueueHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put(self.format(record))


def open_file(path):
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - открыть файл программой по умолчанию
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


class App:
    def __init__(self, root, file, run_monitoring):
        self.root, self.file, self.run_monitoring = root, file, run_monitoring
        self.page = os.path.splitext(file)[0] + ".html"
        self.q = queue.Queue()
        self.busy = False

        root.title("Мониторинг уровня заработных плат")
        root.geometry("980x700")
        root.minsize(760, 560)
        style = ttk.Style()
        style.configure("Big.TButton", font=("Segoe UI", 11, "bold"), padding=8)
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))

        top = ttk.Frame(root, padding=(14, 12, 14, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Мониторинг уровня заработных плат", style="Title.TLabel").pack(anchor="w")
        ttk.Label(top, text=f"Файл настроек и отчёта: {os.path.abspath(file)}", foreground="#666").pack(anchor="w")

        key = ttk.Frame(root, padding=(14, 6))
        key.pack(fill="x")
        ttk.Label(key, text="Ключ SuperJob:").pack(side="left")
        self.key_var = tk.StringVar(value=os.environ.get("SUPERJOB_KEY", ""))
        ttk.Entry(key, textvariable=self.key_var, show="•", width=48).pack(side="left", padx=6)
        ttk.Button(key, text="Сохранить ключ", command=self.save_key).pack(side="left")
        self.key_state = ttk.Label(key, foreground="#666")
        self.key_state.pack(side="left", padx=8)
        self._show_key_state()

        lists = ttk.Frame(root, padding=(14, 6))
        lists.pack(fill="both", expand=True)
        lists.columnconfigure(0, weight=3)
        lists.columnconfigure(1, weight=1)
        lists.rowconfigure(0, weight=1)
        self.pos_vars, self.loc_vars = {}, {}
        self._checklist(lists, 0, "Должности", self.pos_vars)
        self._checklist(lists, 1, "Города", self.loc_vars)

        buttons = ttk.Frame(root, padding=(14, 6))
        buttons.pack(fill="x")
        self.run_btn = ttk.Button(buttons, text="▶  Собрать данные", style="Big.TButton", command=self.start)
        self.run_btn.pack(side="left")
        ttk.Button(buttons, text="Открыть Excel", command=lambda: self.open(self.file)).pack(side="left", padx=8)
        ttk.Button(buttons, text="Открыть страницу с подбором",
                   command=lambda: self.open(self.page)).pack(side="left")
        self.progress = ttk.Progressbar(buttons, mode="determinate", length=220)
        self.progress.pack(side="right")

        log_frame = ttk.Frame(root, padding=(14, 4, 14, 12))
        log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(log_frame, height=10, wrap="word", state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.load_settings()
        root.after(200, self.poll)

    # ---------- списки с галочками ----------
    def _checklist(self, parent, column, title, store):
        box = ttk.LabelFrame(parent, text=title, padding=6)
        box.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0))
        bar = ttk.Frame(box)
        bar.pack(fill="x")
        ttk.Button(bar, text="Все", width=6, command=lambda: [v.set(True) for v in store.values()]).pack(side="left")
        ttk.Button(bar, text="Ни одной", width=9,
                   command=lambda: [v.set(False) for v in store.values()]).pack(side="left", padx=4)
        canvas = tk.Canvas(box, highlightthickness=0)
        inner = ttk.Frame(canvas)
        scroll = ttk.Scrollbar(box, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))
        canvas.pack(side="left", fill="both", expand=True, pady=(6, 0))
        scroll.pack(side="right", fill="y")
        if column == 0:
            self.pos_box = inner
        else:
            self.loc_box = inner

    def load_settings(self):
        if not os.path.exists(self.file):
            create_template(self.file)
            self.write_log(f"Создан файл с примером настроек: {os.path.abspath(self.file)}")
        rows = read_settings_rows(self.file)
        for widget in list(self.pos_box.children.values()) + list(self.loc_box.children.values()):
            widget.destroy()
        self.pos_vars.clear()
        self.loc_vars.clear()
        for name, location, enabled in rows:
            if name not in self.pos_vars:
                self.pos_vars[name] = tk.BooleanVar(value=False)
                ttk.Checkbutton(self.pos_box, text=name, variable=self.pos_vars[name]).pack(anchor="w")
            if location not in self.loc_vars:
                self.loc_vars[location] = tk.BooleanVar(value=False)
                ttk.Checkbutton(self.loc_box, text=location, variable=self.loc_vars[location]).pack(anchor="w")
            if enabled:
                self.pos_vars[name].set(True)
                self.loc_vars[location].set(True)

    # ---------- ключ ----------
    def _show_key_state(self):
        self.key_state.configure(text="ключ задан" if os.environ.get("SUPERJOB_KEY") else
                                 "без ключа SuperJob пропускается")

    def save_key(self):
        key = self.key_var.get().strip()
        os.environ["SUPERJOB_KEY"] = key
        if sys.platform == "win32" and key:
            subprocess.run(["setx", "SUPERJOB_KEY", key], capture_output=True, check=False)
        self._show_key_state()
        self.write_log("Ключ SuperJob сохранён." if key else "Ключ SuperJob убран.")

    # ---------- запуск ----------
    def start(self):
        if self.busy:
            return
        positions = {p for p, v in self.pos_vars.items() if v.get()}
        locations = {loc for loc, v in self.loc_vars.items() if v.get()}
        if not positions or not locations:
            messagebox.showwarning("Мониторинг", "Отметьте хотя бы одну должность и один город")
            return
        try:
            set_enabled(self.file, positions, locations)
        except WorkbookLocked as exc:
            messagebox.showerror("Мониторинг", str(exc))
            return
        if self.key_var.get().strip() != os.environ.get("SUPERJOB_KEY", ""):
            self.save_key()
        self.busy = True
        self.run_btn.state(["disabled"])
        self.progress.configure(value=0, maximum=100)
        self.write_log(f"Сбор: {len(positions)} должностей × {len(locations)} городов. "
                       "Это может занять 10-30 минут, окно можно свернуть.")
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        handler = QueueHandler(self.q)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(handler)
        try:
            code = self.run_monitoring(self.file, self.q.put)
        except Exception as exc:  # показать ошибку в окне, а не молча упасть
            self.q.put(f"Ошибка: {exc}")
            code = 1
        finally:
            logging.getLogger().removeHandler(handler)
        self.q.put(("done", code))

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple) and item[0] == "done":
                    self.finish(item[1])
                    continue
                m = PROGRESS.search(item)
                if m:
                    self.progress.configure(maximum=int(m.group(2)), value=int(m.group(1)))
                self.write_log(item)
        except queue.Empty:
            pass
        self.root.after(200, self.poll)

    def finish(self, code):
        self.busy = False
        self.run_btn.state(["!disabled"])
        if code == 0:
            self.progress.configure(value=self.progress["maximum"])
            self.write_log("Готово. Открываю страницу с подбором.")
            self.open(self.page)
        else:
            messagebox.showerror("Мониторинг", "Отчёт не обновлён, причина - в журнале внизу окна")

    def open(self, path):
        if os.path.exists(path):
            open_file(os.path.abspath(path))
        else:
            messagebox.showinfo("Мониторинг", "Файла ещё нет: сначала нажмите «Собрать данные»")

    def write_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", str(text) + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")


def run_gui(file, run_monitoring):
    root = tk.Tk()
    App(root, file, run_monitoring)
    root.mainloop()
    return 0
