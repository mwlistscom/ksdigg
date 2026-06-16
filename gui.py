"""
King Soopers Scraper - Desktop GUI
==================================
A stdlib-only (Tkinter) control panel for the scraper toolkit. It orchestrates
the existing command-line scripts as subprocesses, streams their output live,
shows a summary of the local database, and opens the generated reports.

No third-party dependencies are required to RUN this GUI itself. The scripts it
launches (scrape_kroger.py, check_prices.py, generate_report.py) need the
project's packages (playwright, pandas, matplotlib, bs4, openpyxl) installed in
the interpreter you select at the top of the window.

Run with:  python gui.py
"""

import os
import sys
import json
import queue
import socket
import sqlite3
import threading
import subprocess
import webbrowser
from datetime import datetime

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

# --- PATHS / CONSTANTS ---
APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(APP_DIR, "king_soopers_data.db")
CONFIG_FILE = os.path.join(APP_DIR, "gui_config.json")
CHROME_PROFILE = os.path.join(APP_DIR, "chrome_profile")

REPORT_HTML = os.path.join(APP_DIR, "king_soopers_report.html")
REPORT_XLSX = os.path.join(APP_DIR, "king_soopers_report.xlsx")
INFLATION_HTML = os.path.join(APP_DIR, "inflation_report.html")

CHROME_DEBUG_PORT = 9222

# Color palette (matches the report's blue/green theme)
BG = "#f4f4f9"
CARD = "#ffffff"
ACCENT = "#2980b9"
ACCENT_DARK = "#21618c"
GREEN = "#27ae60"
RED = "#c0392b"
MUTED = "#7f8c8d"
TEXT = "#2c3e50"


# ---------------------------------------------------------------------------
# Interpreter discovery
# ---------------------------------------------------------------------------
def find_python_candidates():
    """Return a list of plausible python executables, best guess first."""
    candidates = []

    # 1. The project venv (preferred if it works)
    venv_py = os.path.join(APP_DIR, "venv", "Scripts", "python.exe")
    if os.path.exists(venv_py):
        candidates.append(venv_py)

    # 2. Whatever is running this GUI
    if sys.executable and sys.executable not in candidates:
        candidates.append(sys.executable)

    # 3. Common command names on PATH
    for name in ("python", "python3", "py"):
        candidates.append(name)

    return candidates


def python_works(path):
    """Return version string if the interpreter runs, else None."""
    try:
        out = subprocess.run(
            [path, "--version"],
            capture_output=True, text=True, timeout=8,
            creationflags=_no_window_flag(),
        )
        text = (out.stdout or "") + (out.stderr or "")
        if out.returncode == 0 and "not found" not in text.lower() \
                and text.strip().lower().startswith("python"):
            return text.strip()
    except Exception:
        pass
    return None


def _no_window_flag():
    """Avoid flashing a console window on Windows for short probes."""
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


# ---------------------------------------------------------------------------
# Config persistence
# ---------------------------------------------------------------------------
def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
class ScraperGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("King Soopers Scraper - Control Panel")
        self.geometry("960x720")
        self.minsize(820, 600)
        self.configure(bg=BG)

        self.cfg = load_config()
        self.proc = None                  # currently running subprocess
        self.out_queue = queue.Queue()    # subprocess output -> GUI
        self.running_label = None         # name of the running task

        self._build_styles()
        self._build_header()
        self._build_stats()
        self._build_actions()
        self._build_log()
        self._build_statusbar()

        self._init_interpreter()
        self.refresh_stats()
        self.after(80, self._drain_output)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---- styling ----
    def _build_styles(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD, relief="flat")
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("Muted.TLabel", background=CARD, foreground=MUTED,
                        font=("Segoe UI", 8))
        style.configure("Stat.TLabel", background=CARD, foreground=ACCENT,
                        font=("Segoe UI", 16, "bold"))
        style.configure("H1.TLabel", background=BG, foreground=TEXT,
                        font=("Segoe UI", 18, "bold"))
        style.configure("H2.TLabel", background=BG, foreground="#34495e",
                        font=("Segoe UI", 11, "bold"))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"),
                        padding=8)
        style.configure("TButton", padding=6)

    # ---- header (title + interpreter) ----
    def _build_header(self):
        head = ttk.Frame(self, padding=(16, 12, 16, 4))
        head.pack(fill="x")

        ttk.Label(head, text="🛒  King Soopers Scraper",
                  style="H1.TLabel").pack(anchor="w")
        ttk.Label(head, text="Scrape purchase history · track prices · build reports",
                  style="TLabel", foreground=MUTED).pack(anchor="w")

        row = ttk.Frame(head)
        row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text="Python:").pack(side="left")
        self.interp_var = tk.StringVar(value="(detecting…)")
        self.interp_entry = ttk.Entry(row, textvariable=self.interp_var)
        self.interp_entry.pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=self._browse_python).pack(side="left")
        ttk.Button(row, text="Test", command=self._test_python).pack(side="left", padx=(6, 0))
        self.interp_status = ttk.Label(row, text="●", foreground=MUTED)
        self.interp_status.pack(side="left", padx=(8, 0))

    # ---- stats cards ----
    def _build_stats(self):
        wrap = ttk.Frame(self, padding=(16, 8))
        wrap.pack(fill="x")
        top = ttk.Frame(wrap)
        top.pack(fill="x")
        ttk.Label(top, text="Database Overview", style="H2.TLabel").pack(side="left")
        ttk.Button(top, text="↻ Refresh", command=self.refresh_stats).pack(side="right")

        grid = ttk.Frame(wrap)
        grid.pack(fill="x", pady=(8, 0))
        for i in range(4):
            grid.columnconfigure(i, weight=1)

        self.stat_vars = {}
        cards = [
            ("orders", "Orders"),
            ("items", "Items Logged"),
            ("unique", "Unique Products"),
            ("spend", "Total Spent"),
            ("range", "Date Range"),
            ("prices", "Price Checks"),
            ("last_price", "Last Price Check"),
            ("db", "Database"),
        ]
        for idx, (key, label) in enumerate(cards):
            r, c = divmod(idx, 4)
            card = ttk.Frame(grid, style="Card.TFrame", padding=12)
            card.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)
            var = tk.StringVar(value="–")
            self.stat_vars[key] = var
            ttk.Label(card, textvariable=var, style="Stat.TLabel").pack(anchor="w")
            ttk.Label(card, text=label.upper(), style="Muted.TLabel").pack(anchor="w")

    # ---- action buttons ----
    def _build_actions(self):
        wrap = ttk.Frame(self, padding=(16, 4))
        wrap.pack(fill="x")
        ttk.Label(wrap, text="Actions", style="H2.TLabel").pack(anchor="w")

        grid = ttk.Frame(wrap)
        grid.pack(fill="x", pady=(8, 0))
        for i in range(3):
            grid.columnconfigure(i, weight=1)

        self.action_buttons = []

        def add(row, col, text, desc, cmd, style="Accent.TButton"):
            cell = ttk.Frame(grid, style="Card.TFrame", padding=10)
            cell.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            btn = ttk.Button(cell, text=text, command=cmd, style=style)
            btn.pack(fill="x")
            ttk.Label(cell, text=desc, style="Muted.TLabel",
                      wraplength=260, justify="left").pack(anchor="w", pady=(6, 0))
            self.action_buttons.append(btn)
            return btn

        add(0, 0, "① Scrape History",
            "Open a browser and pull your King Soopers order receipts into the database.",
            self.run_scrape)
        add(0, 1, "② Launch Chrome (debug)",
            "Start Chrome on port 9222 with your saved profile, required before checking prices.",
            self.launch_chrome, style="TButton")
        add(0, 2, "③ Check Prices",
            "Look up current prices for items not refreshed in 30 days (needs debug Chrome).",
            self.run_check_prices)
        add(1, 0, "④ Generate Report",
            "Build the HTML purchase-history report with charts and price trends.",
            self.run_report)
        add(1, 1, "Open HTML Report",
            "Open the most recently generated king_soopers_report.html in your browser.",
            self.open_html_report, style="TButton")
        add(1, 2, "Open Folder / Files",
            "Open the project folder, the Excel report, or the inflation report.",
            self.open_files_menu, style="TButton")

    # ---- log panel ----
    def _build_log(self):
        wrap = ttk.Frame(self, padding=(16, 8))
        wrap.pack(fill="both", expand=True)

        top = ttk.Frame(wrap)
        top.pack(fill="x")
        ttk.Label(top, text="Output Log", style="H2.TLabel").pack(side="left")
        ttk.Button(top, text="Clear", command=self.clear_log).pack(side="right")
        self.stop_btn = ttk.Button(top, text="■ Stop Task", command=self.stop_task,
                                   state="disabled")
        self.stop_btn.pack(side="right", padx=(0, 6))

        self.log = scrolledtext.ScrolledText(
            wrap, wrap="word", height=12, bg="#1e272e", fg="#dfe6e9",
            insertbackground="#dfe6e9", font=("Consolas", 9), relief="flat",
            padx=10, pady=8,
        )
        self.log.pack(fill="both", expand=True, pady=(8, 0))
        self.log.tag_config("info", foreground="#74b9ff")
        self.log.tag_config("ok", foreground="#55efc4")
        self.log.tag_config("err", foreground="#ff7675")
        self.log.configure(state="disabled")

        # stdin sender (for the CAPTCHA "Press Enter" prompt in check_prices)
        srow = ttk.Frame(wrap)
        srow.pack(fill="x", pady=(6, 0))
        ttk.Label(srow, text="Send to task:").pack(side="left")
        self.stdin_var = tk.StringVar()
        ent = ttk.Entry(srow, textvariable=self.stdin_var)
        ent.pack(side="left", fill="x", expand=True, padx=6)
        ent.bind("<Return>", lambda e: self.send_stdin())
        ttk.Button(srow, text="Send ⏎", command=self.send_stdin).pack(side="left")

    def _build_statusbar(self):
        self.status_var = tk.StringVar(value="Ready.")
        bar = ttk.Label(self, textvariable=self.status_var, anchor="w",
                        background="#dfe6e9", foreground=TEXT, padding=(12, 4))
        bar.pack(fill="x", side="bottom")

    # -------------------------------------------------------------------
    # Interpreter handling
    # -------------------------------------------------------------------
    def _init_interpreter(self):
        saved = self.cfg.get("python")
        if saved and python_works(saved):
            self._set_interpreter(saved, validated=True)
            return
        for cand in find_python_candidates():
            ver = python_works(cand)
            if ver:
                self._set_interpreter(cand, validated=True, version=ver)
                return
        # nothing worked
        self.interp_var.set(saved or "python")
        self.interp_status.config(foreground=RED)
        self.log_line(
            "[!] No working Python interpreter found. The venv's base Python "
            "(3.14) is missing. Install Python 3.12+ and select it above, or "
            "reinstall the packages. See the notes in the README.\n", "err")

    def _set_interpreter(self, path, validated=False, version=None):
        self.interp_var.set(path)
        self.cfg["python"] = path
        save_config(self.cfg)
        if validated:
            self.interp_status.config(foreground=GREEN)
            self.set_status(f"Interpreter OK: {version or path}")

    def _browse_python(self):
        path = filedialog.askopenfilename(
            title="Select python.exe",
            filetypes=[("Python", "python*.exe"), ("All files", "*.*")],
        )
        if path:
            self._test_python(path)

    def _test_python(self, path=None):
        path = path or self.interp_var.get().strip()
        ver = python_works(path)
        if ver:
            self._set_interpreter(path, validated=True, version=ver)
            self.log_line(f"[+] Interpreter OK: {ver} -> {path}\n", "ok")
        else:
            self.interp_status.config(foreground=RED)
            self.set_status("Interpreter does not run.")
            self.log_line(f"[!] Could not run interpreter: {path}\n", "err")

    def _python(self):
        return self.interp_var.get().strip()

    # -------------------------------------------------------------------
    # Database stats
    # -------------------------------------------------------------------
    def refresh_stats(self):
        if not os.path.exists(DB_FILE):
            for v in self.stat_vars.values():
                v.set("–")
            self.stat_vars["db"].set("missing")
            self.set_status("Database not found yet — run a scrape first.")
            return
        try:
            conn = sqlite3.connect(DB_FILE)
            c = conn.cursor()

            def scalar(q, default=0):
                try:
                    c.execute(q)
                    r = c.fetchone()
                    return r[0] if r and r[0] is not None else default
                except sqlite3.Error:
                    return default

            orders = scalar("SELECT COUNT(*) FROM orders")
            items = scalar("SELECT COUNT(*) FROM items")
            unique = scalar("SELECT COUNT(DISTINCT upc) FROM items "
                            "WHERE upc NOT IN ('UNKNOWN','FUEL')")
            spend = scalar("SELECT SUM(total_price) FROM items", 0.0)
            prices = scalar("SELECT COUNT(*) FROM price_history")
            last_price = None
            try:
                c.execute("SELECT MAX(check_date) FROM price_history")
                last_price = c.fetchone()[0]
            except sqlite3.Error:
                pass

            dmin = dmax = None
            try:
                c.execute("SELECT MIN(purchase_date), MAX(purchase_date) FROM items")
                dmin, dmax = c.fetchone()
            except sqlite3.Error:
                pass
            conn.close()

            self.stat_vars["orders"].set(f"{orders:,}")
            self.stat_vars["items"].set(f"{items:,}")
            self.stat_vars["unique"].set(f"{unique:,}")
            self.stat_vars["spend"].set(f"${spend:,.2f}")
            self.stat_vars["prices"].set(f"{prices:,}")
            self.stat_vars["last_price"].set(last_price or "never")
            self.stat_vars["range"].set(
                f"{(dmin or '?')[:10]} →\n{(dmax or '?')[:10]}" if dmin else "–")
            size_mb = os.path.getsize(DB_FILE) / (1024 * 1024)
            self.stat_vars["db"].set(f"{size_mb:.1f} MB")
            self.set_status("Stats refreshed.")
        except Exception as e:
            self.set_status(f"Could not read database: {e}")

    # -------------------------------------------------------------------
    # Task execution
    # -------------------------------------------------------------------
    def _guard(self):
        """Return True if it's OK to start a new task."""
        if self.proc is not None and self.proc.poll() is None:
            messagebox.showwarning(
                "Task running",
                f"'{self.running_label}' is still running. Stop it first.")
            return False
        if not python_works(self._python()):
            messagebox.showerror(
                "No Python",
                "The selected Python interpreter doesn't run. "
                "Pick a valid python.exe at the top of the window.")
            return False
        return True

    def run_script(self, script, label, extra_note=None):
        if not self._guard():
            return
        script_path = os.path.join(APP_DIR, script)
        if not os.path.exists(script_path):
            messagebox.showerror("Missing script", f"Not found: {script}")
            return
        self.running_label = label
        self._set_busy(True)
        self.log_line(f"\n{'='*60}\n[*] Running: {label}  ({script})\n{'='*60}\n", "info")
        if extra_note:
            self.log_line(extra_note + "\n", "info")

        cmd = [self._python(), "-u", script_path]
        t = threading.Thread(target=self._worker, args=(cmd,), daemon=True)
        t.start()

    def _worker(self, cmd):
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=APP_DIR,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE, text=True, bufsize=1,
                creationflags=_no_window_flag(),
            )
        except Exception as e:
            self.out_queue.put(("err", f"[!] Failed to launch: {e}\n"))
            self.out_queue.put(("__done__", 1))
            return

        for line in self.proc.stdout:
            tag = "info"
            low = line.lower()
            if "[+]" in line or "done" in low or "saved" in low or "created" in low:
                tag = "ok"
            elif "[!]" in line or "error" in low or "failed" in low or "denied" in low:
                tag = "err"
            self.out_queue.put((tag, line))

        code = self.proc.wait()
        self.out_queue.put(("__done__", code))

    def _drain_output(self):
        try:
            while True:
                tag, payload = self.out_queue.get_nowait()
                if tag == "__done__":
                    self._task_finished(payload)
                else:
                    self.log_line(payload, tag)
        except queue.Empty:
            pass
        self.after(80, self._drain_output)

    def _task_finished(self, code):
        ok = (code == 0)
        self.log_line(
            f"[{'+' if ok else '!'}] '{self.running_label}' finished "
            f"(exit code {code}).\n", "ok" if ok else "err")
        self.proc = None
        self._set_busy(False)
        self.refresh_stats()
        # Offer to open the report after a successful generation
        if ok and self.running_label == "Generate Report" and os.path.exists(REPORT_HTML):
            if messagebox.askyesno("Report ready", "Open the HTML report now?"):
                self.open_html_report()
        self.running_label = None

    def stop_task(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.log_line("[!] Task terminated by user.\n", "err")
            except Exception as e:
                self.log_line(f"[!] Could not stop task: {e}\n", "err")

    def send_stdin(self):
        text = self.stdin_var.get()
        self.stdin_var.set("")
        if self.proc and self.proc.poll() is None and self.proc.stdin:
            try:
                self.proc.stdin.write(text + "\n")
                self.proc.stdin.flush()
                self.log_line(f"> {text}\n", "info")
            except Exception as e:
                self.log_line(f"[!] Could not send input: {e}\n", "err")
        else:
            self.set_status("No running task to send input to.")

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for b in self.action_buttons:
            b.config(state=state)
        self.stop_btn.config(state="normal" if busy else "disabled")
        self.set_status(("Running: " + self.running_label) if busy else "Ready.")

    # -------------------------------------------------------------------
    # Action handlers
    # -------------------------------------------------------------------
    def run_scrape(self):
        self.run_script(
            "scrape_kroger.py", "Scrape History",
            "[i] A browser window will open. Log in if prompted, then navigate to "
            "'My Purchases'. Scraping starts automatically once orders are detected.")

    def run_check_prices(self):
        # check_prices attaches to the debug Chrome (port 9222), which is a
        # SEPARATE window from the scraper's browser. If it isn't running, give
        # a clear instruction instead of letting the script fail with ECONNREFUSED.
        if not self._debug_chrome_up():
            if messagebox.askyesno(
                    "Debug Chrome not running",
                    "Check Prices needs the debug Chrome (port "
                    f"{CHROME_DEBUG_PORT}), which isn't running.\n\n"
                    "Launch it now? You'll need to be logged in to King Soopers "
                    "in that window before prices can be checked."):
                self.launch_chrome()
                self.set_status("Log in to the Chrome window, then click Check Prices again.")
            return
        self.run_script(
            "check_prices.py", "Check Prices",
            "[i] Connected to debug Chrome on port "
            f"{CHROME_DEBUG_PORT}. If you hit a CAPTCHA, solve it in the browser, "
            "then type anything in 'Send to task' and press ⏎.")

    @staticmethod
    def _debug_chrome_up():
        """True if something is listening on the Chrome debug port."""
        try:
            with socket.create_connection(("127.0.0.1", CHROME_DEBUG_PORT), timeout=1.5):
                return True
        except OSError:
            return False

    def run_report(self):
        self.run_script("generate_report.py", "Generate Report")

    def launch_chrome(self):
        """Start Chrome with remote debugging so check_prices can attach."""
        chrome = self._find_chrome()
        if not chrome:
            messagebox.showerror(
                "Chrome not found",
                "Could not locate chrome.exe. Open Chrome manually with:\n\n"
                f'--remote-debugging-port={CHROME_DEBUG_PORT} '
                f'--user-data-dir="{CHROME_PROFILE}"')
            return
        try:
            subprocess.Popen([
                chrome,
                f"--remote-debugging-port={CHROME_DEBUG_PORT}",
                f"--user-data-dir={CHROME_PROFILE}",
                "https://www.kingsoopers.com/",
            ])
            self.log_line(
                f"[+] Launched Chrome on debug port {CHROME_DEBUG_PORT}.\n"
                "    Log in / solve any CAPTCHA, then run 'Check Prices'.\n", "ok")
            self.set_status("Chrome launched in debug mode.")
        except Exception as e:
            messagebox.showerror("Launch failed", str(e))

    def _find_chrome(self):
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return None

    def open_html_report(self):
        if os.path.exists(REPORT_HTML):
            webbrowser.open(REPORT_HTML)
            self.set_status("Opened HTML report.")
        else:
            messagebox.showinfo(
                "No report yet",
                "king_soopers_report.html doesn't exist. "
                "Run 'Generate Report' first.")

    def open_files_menu(self):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Open project folder",
                         command=lambda: self._open_path(APP_DIR))
        menu.add_separator()
        menu.add_command(
            label="Open Excel report" + ("" if os.path.exists(REPORT_XLSX) else "  (missing)"),
            command=lambda: self._open_path(REPORT_XLSX),
            state="normal" if os.path.exists(REPORT_XLSX) else "disabled")
        menu.add_command(
            label="Open inflation report" + ("" if os.path.exists(INFLATION_HTML) else "  (missing)"),
            command=lambda: self._open_path(INFLATION_HTML),
            state="normal" if os.path.exists(INFLATION_HTML) else "disabled")
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def _open_path(self, path):
        if not os.path.exists(path):
            messagebox.showinfo("Not found", f"Does not exist:\n{path}")
            return
        try:
            if os.name == "nt":
                os.startfile(path)  # noqa: this is the native opener on Windows
            else:
                webbrowser.open(path)
        except Exception as e:
            messagebox.showerror("Could not open", str(e))

    # -------------------------------------------------------------------
    # Logging helpers
    # -------------------------------------------------------------------
    def log_line(self, text, tag="info"):
        self.log.configure(state="normal")
        self.log.insert("end", text, tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def set_status(self, text):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.status_var.set(f"[{stamp}]  {text}")

    def _on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno(
                    "Task running",
                    f"'{self.running_label}' is still running. Quit anyway?"):
                return
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    app = ScraperGUI()
    app.mainloop()
