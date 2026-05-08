import tkinter as tk
from tkinter import ttk
from collections import deque
import psutil
import subprocess
import json
import threading
import time
import sys
import os

# ── Config / Theme ────────────────────────────────────────────────────────────
_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)),
    "settings.json",
)

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH) as f:
            return json.load(f)
    except Exception:
        return {}

def _save_config(data: dict):
    try:
        with open(_CONFIG_PATH, "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass

def _system_theme() -> str:
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        winreg.CloseKey(k)
        return "light" if v else "dark"
    except Exception:
        return "dark"

_CONFIG     = _load_config()
_THEME_NAME = _CONFIG.get("theme", "dark")
_RESOLVED   = _system_theme() if _THEME_NAME == "system" else _THEME_NAME

_THEMES = {
    "dark":  {"bg": "#1e1e2e", "card": "#2a2a3e", "accent": "#7c3aed", "text": "#e2e8f0", "subtext": "#94a3b8", "on_accent": "#ffffff"},
    "light": {"bg": "#f0f4f8", "card": "#ffffff",  "accent": "#7c3aed", "text": "#1e293b", "subtext": "#64748b", "on_accent": "#ffffff"},
    "xp":    {"bg": "#ece9d8", "card": "#ffffff",  "accent": "#316ac5", "text": "#000000", "subtext": "#555555", "on_accent": "#ffffff"},
    "win8":  {"bg": "#171717", "card": "#2b2b2b",  "accent": "#0078d7", "text": "#ffffff", "subtext": "#aaaaaa", "on_accent": "#ffffff"},
    "win10": {"bg": "#f2f2f2", "card": "#ffffff",  "accent": "#0078d7", "text": "#000000", "subtext": "#767676", "on_accent": "#ffffff"},
    "win11": {"bg": "#f3f3f3", "card": "#ffffff",  "accent": "#005fb8", "text": "#000000", "subtext": "#605e5c", "on_accent": "#ffffff"},
}

_T      = _THEMES.get(_RESOLVED, _THEMES["dark"])
DARK_BG = _T["bg"]
CARD_BG = _T["card"]
ACCENT  = _T["accent"]
TEXT    = _T["text"]
SUBTEXT = _T["subtext"]
WHITE   = _T["on_accent"]

GREEN  = "#22c55e"
YELLOW = "#eab308"
RED    = "#ef4444"

CALCULATING = "Calculating…"
FONT        = "Segoe UI"

CHEM_MAP = {
    1: "Other", 2: "Unknown", 3: "Lead Acid",
    4: "Nickel Cadmium", 5: "Nickel Metal Hydride",
    6: "Lithium-ion", 7: "Zinc Air", 8: "Lithium Polymer",
}

# ── WMI / PowerShell scripts ──────────────────────────────────────────────────
WMI_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$static  = Get-WmiObject -Namespace ROOT\WMI -Class BatteryStaticData            | Select-Object -First 1
$fullCap = Get-WmiObject -Namespace ROOT\WMI -Class BatteryFullChargedCapacity    | Select-Object -First 1
$win32   = Get-WmiObject -Class Win32_Battery                                     | Select-Object -First 1
[PSCustomObject]@{
    DesignCapacity     = if ($static)  { $static.DesignedCapacity }        else { $null }
    FullChargeCapacity = if ($fullCap) { $fullCap.FullChargedCapacity }    else { $null }
    CycleCount         = if ($static)  { $static.CycleCount }              else { $null }
    SerialNumber       = if ($static)  { $static.SerialNumber }            else { 'N/A' }
    Name               = if ($win32)   { $win32.Name }                     else { 'N/A' }
    DeviceID           = if ($win32)   { $win32.DeviceID }                 else { 'N/A' }
    Manufacturer       = if ($static -and $static.ManufactureName) { $static.ManufactureName } elseif ($win32) { $win32.Manufacturer } else { 'N/A' }
    Chemistry          = if ($win32)   { $win32.Chemistry }                else { $null }
} | ConvertTo-Json
"""

BATTERY_REPORT_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$f = "$env:TEMP\batt_chk_$(Get-Random).html"
powercfg /batteryreport /output $f 2>&1 | Out-Null
if (Test-Path $f) {
    $html = [System.IO.File]::ReadAllText($f)
    Remove-Item $f -Force -ErrorAction SilentlyContinue
    $m = [regex]::Match($html, 'SINCE\s+OS\s+INSTALL\s*</td>\s*<td[^>]*>\s*([^<]+?)\s*</td>',
         [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
    if ($m.Success) { $m.Groups[1].Value.Trim() } else { 'N/A' }
} else { 'N/A' }
"""

# ── Data helpers ──────────────────────────────────────────────────────────────
def get_psutil_info() -> dict:
    info: dict = {}
    bat = psutil.sensors_battery()
    if bat:
        info["percentage"]    = round(bat.percent, 1)
        info["power_plugged"] = bat.power_plugged
        secs = bat.secsleft
        if secs == psutil.POWER_TIME_UNLIMITED:
            info["time_left"] = "Fully charged / plugged in"
        elif secs == psutil.POWER_TIME_UNKNOWN or secs < 0:
            info["time_left"] = CALCULATING
        else:
            h, m = divmod(secs // 60, 60)
            info["time_left"] = f"{h}h {m}m remaining"
    else:
        info["percentage"]    = 0
        info["power_plugged"] = False
        info["time_left"]     = "No battery detected"
    return info


def get_wmi_info() -> dict:
    info: dict = {}
    try:
        result = subprocess.run(
            ["powershell", "-ExecutionPolicy", "Bypass", "-NoProfile", "-Command", WMI_SCRIPT],
            capture_output=True, text=True, timeout=15,
            creationflags=0x08000000,
        )
        if result.stdout.strip():
            wmi    = json.loads(result.stdout.strip())
            design = wmi.get("DesignCapacity")
            full   = wmi.get("FullChargeCapacity")
            cycle  = wmi.get("CycleCount")
            info["design_capacity"]      = int(design) if design else None
            info["full_charge_capacity"] = int(full)   if full   else None
            info["cycle_count"]          = int(cycle)  if cycle  else None
            info["serial_number"]        = (wmi.get("SerialNumber") or "N/A").strip() or "N/A"
            info["battery_name"]         = wmi.get("Name", "N/A")
            info["device_id"]            = wmi.get("DeviceID", "N/A")
            info["manufacturer"]         = (wmi.get("Manufacturer") or "N/A").strip() or "N/A"
            chem_code                    = wmi.get("Chemistry")
            info["chemistry"]            = CHEM_MAP.get(chem_code, "Unknown") if chem_code else "Unknown"
            if design and full and int(design) > 0:
                info["health"] = round(int(full) / int(design) * 100, 1)
            else:
                info["health"] = None
    except Exception:
        pass
    return info


def get_battery_report_info() -> dict:
    try:
        result = subprocess.run(
            ["powershell", "-ExecutionPolicy", "Bypass", "-NoProfile", "-Command", BATTERY_REPORT_SCRIPT],
            capture_output=True, text=True, timeout=20,
            creationflags=0x08000000,
        )
        value = result.stdout.strip()
        return {"life_estimate": value if value and value != "N/A" else None}
    except Exception:
        return {"life_estimate": None}


# ── Stress tests ──────────────────────────────────────────────────────────────
class CpuStressTest:
    def __init__(self):
        self._running = False
        self._threads: list = []
        self._t0: float | None = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._t0 = time.monotonic()
        for _ in range(os.cpu_count() or 4):
            t = threading.Thread(target=self._burn, daemon=True)
            t.start()
            self._threads.append(t)

    def _burn(self):
        while self._running:
            x = 0.0
            for i in range(500_000):
                x += i * i ** 0.5

    def stop(self):
        self._running = False
        self._threads.clear()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def elapsed(self) -> float:
        return (time.monotonic() - self._t0) if self._t0 else 0.0


class RamStressTest:
    def __init__(self):
        self._running = False
        self._chunks: list = []
        self._lock = threading.Lock()
        self._t0: float | None = None

    def start(self, target_mb: int):
        if self._running:
            return
        self._running = True
        self._t0 = time.monotonic()
        self._chunks.clear()
        threading.Thread(target=self._alloc, args=(target_mb,), daemon=True).start()

    def _alloc(self, target_mb: int):
        chunk_bytes = 64 * 1024 * 1024
        total_bytes = target_mb * 1024 * 1024
        allocated   = 0
        while self._running and allocated < total_bytes:
            size = min(chunk_bytes, total_bytes - allocated)
            data = bytearray(size)
            for i in range(0, size, 4096):
                data[i] = 0xFF
            with self._lock:
                self._chunks.append(data)
            allocated += size
            time.sleep(0.05)

    def stop(self):
        self._running = False
        with self._lock:
            self._chunks.clear()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def allocated_mb(self) -> int:
        with self._lock:
            return sum(len(c) for c in self._chunks) // (1024 * 1024)

    @property
    def elapsed(self) -> float:
        return (time.monotonic() - self._t0) if self._t0 else 0.0


# ── Settings panel (embedded Frame, not a Toplevel) ───────────────────────────
class SettingsPanel(tk.Frame):
    _PAGES = [
        ("⚡  CPU Stress Test", "cpu"),
        ("💾  RAM Stress Test", "ram"),
        ("🎨  Theme",           "theme"),
        ("ℹ    About",          "about"),
    ]

    def __init__(self, parent: tk.Widget):
        super().__init__(parent, bg=DARK_BG)
        self._cpu = CpuStressTest()
        self._ram = RamStressTest()
        self._poll_id: str | None = None
        self._active_key  = ""
        self._active_btn: tk.Label | None = None
        self._btns: list[tk.Label] = []
        self._build()
        self._select("cpu", self._btns[0])

    # ── layout ────────────────────────────────────────────────────────────────
    def _build(self):
        sidebar = tk.Frame(self, bg=CARD_BG, width=170)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="Settings", font=(FONT, 13, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=18, pady=(22, 10))
        tk.Frame(sidebar, bg=SUBTEXT, height=1).pack(fill="x", padx=12, pady=(0, 10))

        for label, key in self._PAGES:
            btn = tk.Label(sidebar, text=label, font=(FONT, 10),
                           bg=CARD_BG, fg=SUBTEXT, anchor="w",
                           padx=18, pady=12, cursor="hand2")
            btn.pack(fill="x")
            btn.bind("<Button-1>", lambda e, k=key, b=btn: self._select(k, b))
            btn.bind("<Enter>",    lambda e, b=btn: self._hover(b, True))
            btn.bind("<Leave>",    lambda e, b=btn: self._hover(b, False))
            self._btns.append(btn)

        self._content = tk.Frame(self, bg=DARK_BG)
        self._content.pack(side="left", fill="both", expand=True)

    def _hover(self, btn: tk.Label, enter: bool):
        if btn is not self._active_btn:
            btn.config(bg=DARK_BG if enter else CARD_BG)

    def _select(self, key: str, btn: tk.Label):
        if self._poll_id:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        if self._active_btn:
            self._active_btn.config(bg=CARD_BG, fg=SUBTEXT)
        btn.config(bg=ACCENT, fg=WHITE)
        self._active_btn = btn
        self._active_key = key
        for w in self._content.winfo_children():
            w.destroy()
        getattr(self, f"_page_{key}")()

    def on_hide(self):
        if self._poll_id:
            self.after_cancel(self._poll_id)
            self._poll_id = None

    def on_show(self):
        if self._active_key and self._active_btn:
            self._select(self._active_key, self._active_btn)

    # ── shared helpers ────────────────────────────────────────────────────────
    def _page_header(self, title: str, desc: str):
        p = self._content
        tk.Label(p, text=title, font=(FONT, 14, "bold"),
                 bg=DARK_BG, fg=TEXT).pack(anchor="w", pady=(20, 4), padx=20)
        tk.Label(p, text=desc, font=(FONT, 9), wraplength=380,
                 bg=DARK_BG, fg=SUBTEXT, justify="left").pack(anchor="w", padx=20, pady=(0, 12))
        tk.Frame(p, bg=SUBTEXT, height=1).pack(fill="x", padx=20, pady=(0, 16))

    def _metric_card(self, parent: tk.Frame, label: str, value: str,
                     color: str = TEXT) -> tk.Label:
        f = tk.Frame(parent, bg=CARD_BG, padx=14, pady=10)
        f.pack(side="left", padx=(0, 8), expand=True, fill="x")
        tk.Label(f, text=label, font=(FONT, 9), bg=CARD_BG, fg=SUBTEXT).pack(anchor="w")
        lbl = tk.Label(f, text=value, font=(FONT, 16, "bold"), bg=CARD_BG, fg=color)
        lbl.pack(anchor="w")
        return lbl

    def _toggle_btn(self, parent: tk.Frame, test, start_cb, stop_cb) -> tk.Button:
        running = test.is_running

        def toggle():
            if test.is_running:
                stop_cb()
                btn.config(text="▶  Start Test", bg=ACCENT)
            else:
                start_cb()
                btn.config(text="⏹  Stop Test", bg=RED)

        btn = tk.Button(
            parent,
            text="⏹  Stop Test" if running else "▶  Start Test",
            bg=RED if running else ACCENT,
            font=(FONT, 11, "bold"), fg=WHITE,
            bd=0, padx=20, pady=9, cursor="hand2", command=toggle,
        )
        btn.pack(anchor="w", padx=20, pady=(0, 12))
        return btn

    # ── CPU stress page ───────────────────────────────────────────────────────
    def _page_cpu(self):
        cores = os.cpu_count() or "N/A"
        self._page_header("CPU Stress Test",
                          f"Loads all {cores} logical CPU cores to 100% to test "
                          "stability, thermals, and cooling.")

        p = self._content
        metrics = tk.Frame(p, bg=DARK_BG)
        metrics.pack(fill="x", padx=20, pady=(0, 14))
        cpu_lbl   = self._metric_card(metrics, "CPU Usage", "0%",    GREEN)
        temp_lbl  = self._metric_card(metrics, "Temp",      "—",     YELLOW)
        timer_lbl = self._metric_card(metrics, "Elapsed",   "00:00", TEXT)

        tk.Label(p, text="⚠  Save your work before starting — all CPU cores will be maxed out.",
                 font=(FONT, 9), bg=DARK_BG, fg=YELLOW,
                 wraplength=380, justify="left").pack(anchor="w", padx=20, pady=(0, 12))

        self._toggle_btn(p, self._cpu, self._cpu.start, self._cpu.stop)
        self._poll_cpu(cpu_lbl, temp_lbl, timer_lbl)

    def _poll_cpu(self, cpu_lbl: tk.Label, temp_lbl: tk.Label, timer_lbl: tk.Label):
        pct = psutil.cpu_percent(interval=None)
        cpu_lbl.config(text=f"{pct:.0f}%",
                       fg=GREEN if pct < 80 else YELLOW if pct < 95 else RED)
        try:
            temps = psutil.sensors_temperatures()
            core_temp = None
            for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz"):
                if temps.get(key):
                    core_temp = temps[key][0].current
                    break
            temp_lbl.config(text=f"{core_temp:.0f}°C" if core_temp else "N/A")
        except Exception:
            temp_lbl.config(text="N/A")

        if self._cpu.is_running:
            m, s = divmod(int(self._cpu.elapsed), 60)
            timer_lbl.config(text=f"{m:02d}:{s:02d}")

        if self._active_key == "cpu":
            self._poll_id = self.after(500, self._poll_cpu, cpu_lbl, temp_lbl, timer_lbl)

    # ── RAM stress page ───────────────────────────────────────────────────────
    def _page_ram(self):
        vm        = psutil.virtual_memory()
        total_gb  = vm.total / (1024 ** 3)
        target_mb = min(2048, int(vm.available * 0.6 / (1024 * 1024)))

        self._page_header("RAM Stress Test",
                          f"Allocates {target_mb:,} MB (60% of available) to stress-test "
                          f"memory. Total installed: {total_gb:.1f} GB.")

        p = self._content
        metrics = tk.Frame(p, bg=DARK_BG)
        metrics.pack(fill="x", padx=20, pady=(0, 14))
        used_lbl  = self._metric_card(metrics, "RAM Used",  f"{vm.percent:.0f}%", GREEN)
        alloc_lbl = self._metric_card(metrics, "Allocated", "0 MB",               ACCENT)
        timer_lbl = self._metric_card(metrics, "Elapsed",   "00:00",              TEXT)

        tk.Label(p, text="⚠  Clicking Stop frees all allocated memory immediately.",
                 font=(FONT, 9), bg=DARK_BG, fg=YELLOW,
                 wraplength=380, justify="left").pack(anchor="w", padx=20, pady=(0, 12))

        self._toggle_btn(p, self._ram,
                         lambda: self._ram.start(target_mb),
                         self._ram.stop)
        self._poll_ram(used_lbl, alloc_lbl, timer_lbl)

    def _poll_ram(self, used_lbl: tk.Label, alloc_lbl: tk.Label, timer_lbl: tk.Label):
        vm = psutil.virtual_memory()
        used_lbl.config(text=f"{vm.percent:.0f}%",
                        fg=GREEN if vm.percent < 70 else YELLOW if vm.percent < 90 else RED)
        alloc_lbl.config(text=f"{self._ram.allocated_mb:,} MB")

        if self._ram.is_running:
            m, s = divmod(int(self._ram.elapsed), 60)
            timer_lbl.config(text=f"{m:02d}:{s:02d}")

        if self._active_key == "ram":
            self._poll_id = self.after(500, self._poll_ram, used_lbl, alloc_lbl, timer_lbl)

    # ── Theme page ────────────────────────────────────────────────────────────
    def _page_theme(self):
        self._page_header("Theme",
                          "Choose the app appearance. The app restarts automatically to apply.")

        p   = self._content
        var = tk.StringVar(value=_CONFIG.get("theme", "dark"))

        # scrollable area so all options fit
        canvas = tk.Canvas(p, bg=DARK_BG, highlightthickness=0)
        sb = ttk.Scrollbar(p, orient="vertical", command=canvas.yview)
        sf = tk.Frame(canvas, bg=DARK_BG)
        sf.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=sf, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), "units"))
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        app_options = [
            ("dark",   "🌙  Dark Mode",       "Deep dark purple — easy on the eyes at night."),
            ("light",  "☀️  Light Mode",       "Clean white — great in bright environments."),
            ("system", "⚙️  System Default",   "Follows your Windows dark/light mode setting."),
        ]
        win_options = [
            ("xp",    "🖥  Windows XP",   "Classic Luna — silver, beige & cobalt blue."),
            ("win8",  "⬛  Windows 8",    "Flat Metro dark — bold tiles, minimal chrome."),
            ("win10", "🔵  Windows 10",   "Fluent light — clean gray with blue accent."),
            ("win11", "💙  Windows 11",   "Modern Fluent — pure white with deep blue."),
        ]

        def section_label(text: str):
            tk.Label(sf, text=text, font=(FONT, 9, "bold"),
                     bg=DARK_BG, fg=SUBTEXT).pack(anchor="w", padx=20, pady=(10, 4))

        def theme_card(val: str, label: str, desc: str):
            is_active = (val == _CONFIG.get("theme", "dark"))
            card = tk.Frame(sf, bg=CARD_BG, padx=14, pady=8, cursor="hand2",
                            highlightthickness=2,
                            highlightbackground=ACCENT if is_active else CARD_BG)
            card.pack(fill="x", padx=20, pady=(0, 6))
            rb = tk.Radiobutton(card, text=label, variable=var, value=val,
                                font=(FONT, 10, "bold"), bg=CARD_BG, fg=TEXT,
                                selectcolor=CARD_BG, activebackground=CARD_BG,
                                activeforeground=TEXT)
            rb.pack(anchor="w")
            tk.Label(card, text=desc, font=(FONT, 9),
                     bg=CARD_BG, fg=SUBTEXT).pack(anchor="w")
            card.bind("<Button-1>", lambda e, v=val: var.set(v))

        section_label("APP THEMES")
        for val, label, desc in app_options:
            theme_card(val, label, desc)

        section_label("WINDOWS UI STYLE")
        for val, label, desc in win_options:
            theme_card(val, label, desc)

        def apply_theme():
            _save_config({**_CONFIG, "theme": var.get()})
            args = [] if getattr(sys, "frozen", False) else sys.argv
            os.execv(sys.executable, [sys.executable] + args)

        tk.Button(sf, text="Apply & Restart", font=(FONT, 11, "bold"),
                  bg=ACCENT, fg=WHITE, bd=0, padx=20, pady=9,
                  cursor="hand2", command=apply_theme).pack(anchor="w", padx=20, pady=(10, 12))

    # ── About page ────────────────────────────────────────────────────────────
    def _page_about(self):
        p = self._content

        tk.Label(p, text="⚡", font=(FONT, 48), bg=DARK_BG, fg=ACCENT).pack(anchor="w", padx=24, pady=(28, 2))
        tk.Label(p, text="Battery Health Checker",
                 font=(FONT, 17, "bold"), bg=DARK_BG, fg=TEXT).pack(anchor="w", padx=24)
        tk.Label(p, text="Version 1.0.0",
                 font=(FONT, 10), bg=DARK_BG, fg=SUBTEXT).pack(anchor="w", padx=24, pady=(2, 18))

        tk.Frame(p, bg=SUBTEXT, height=1).pack(fill="x", padx=24, pady=(0, 18))

        rows = [
            ("Platform",  "Windows 10 / 11"),
            ("Runtime",   f"Python {sys.version.split()[0]}"),
            ("UI",        "Tkinter"),
            ("Data",      "psutil · WMI · PowerShell"),
            ("Author",    "Chenda Monyoudom"),
        ]
        for label, value in rows:
            row = tk.Frame(p, bg=DARK_BG)
            row.pack(anchor="w", padx=24, pady=3)
            tk.Label(row, text=f"{label}:", font=(FONT, 10),
                     bg=DARK_BG, fg=SUBTEXT, width=10, anchor="w").pack(side="left")
            tk.Label(row, text=value, font=(FONT, 10, "bold"),
                     bg=DARK_BG, fg=TEXT, anchor="w").pack(side="left", padx=(8, 0))

        tk.Label(p, text="Real-time battery monitoring for Windows laptops.",
                 font=(FONT, 9, "italic"), bg=DARK_BG, fg=SUBTEXT).pack(anchor="w", padx=24, pady=(20, 0))

    def cleanup(self):
        if self._poll_id:
            self.after_cancel(self._poll_id)
        self._cpu.stop()
        self._ram.stop()


# ── Main app ──────────────────────────────────────────────────────────────────
class BatteryHealthApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Battery Health Checker")
        self.root.geometry("600x750")
        self.root.configure(bg=DARK_BG)
        self.root.resizable(False, False)
        try:
            self.root.iconbitmap(default="")
        except Exception:
            pass

        self._data: dict = {}
        self._wmi_cache: dict = {}
        self._wmi_lock = threading.Lock()
        self._prev_mwh: float | None = None
        self._prev_ts:  float | None = None
        self._samples: deque = deque(maxlen=120)
        self._last_plugged: bool | None = None
        self._in_settings = False

        self._build_ui()
        self._start_refresh()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI build
    def _build_ui(self):
        # ── header ────────────────────────────────────────────────────────────
        self._header = tk.Frame(self.root, bg=ACCENT, height=56)
        self._header.pack(fill="x")
        self._header.pack_propagate(False)

        self._title_lbl = tk.Label(
            self._header, text="⚡  Battery Health Checker",
            font=(FONT, 16, "bold"), bg=ACCENT, fg=WHITE,
        )
        self._title_lbl.pack(side="left", padx=20, pady=14)

        self._gear_btn = tk.Button(
            self._header, text="", font=("Segoe MDL2 Assets", 15),
            bg=ACCENT, fg=WHITE, bd=0, padx=10, pady=4,
            activebackground=ACCENT, activeforeground=WHITE,
            cursor="hand2", relief="flat", command=self._toggle_settings,
        )
        self._gear_btn.pack(side="right", padx=(0, 8), pady=10)

        self.live_lbl = tk.Label(
            self._header, text="● REALTIME",
            font=(FONT, 10, "bold"), bg=ACCENT, fg=GREEN,
        )
        self.live_lbl.pack(side="right", padx=10, pady=14)

        # ── body — battery view and settings panel share this space ───────────
        self._body = tk.Frame(self.root, bg=DARK_BG)
        self._body.pack(fill="both", expand=True)

        # Battery view
        self._battery_frame = tk.Frame(self._body, bg=DARK_BG)
        self._build_battery_view(self._battery_frame)

        # Settings panel (hidden by default)
        self._settings_panel = SettingsPanel(self._body)

        # Footer
        self.footer_lbl = tk.Label(
            self.root, text="Last updated: —",
            font=(FONT, 8), bg=DARK_BG, fg=SUBTEXT,
        )
        self.footer_lbl.pack(pady=(0, 8))

        # Show battery view first
        self._battery_frame.pack(fill="both", expand=True)

    def _toggle_settings(self):
        if self._in_settings:
            self._settings_panel.on_hide()
            self._settings_panel.pack_forget()
            self._battery_frame.pack(fill="both", expand=True)
            self.footer_lbl.pack(pady=(0, 8))
            self._gear_btn.config(text="", font=("Segoe MDL2 Assets", 15))
            self.live_lbl.pack(side="right", padx=10, pady=14)
            self._in_settings = False
        else:
            self.footer_lbl.pack_forget()
            self.live_lbl.pack_forget()
            self._battery_frame.pack_forget()
            self._settings_panel.pack(fill="both", expand=True)
            self._settings_panel.on_show()
            self._gear_btn.config(text="✕", font=(FONT, 15))
            self._in_settings = True

    def _build_battery_view(self, parent: tk.Frame):
        style = ttk.Style()
        style.theme_use("default")
        style.configure("Slim.Vertical.TScrollbar",
                        background=ACCENT, troughcolor=CARD_BG,
                        arrowcolor=WHITE, bordercolor=DARK_BG, width=10)

        scrollbar = ttk.Scrollbar(parent, orient="vertical",
                                  style="Slim.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")

        self._scroll_cv = tk.Canvas(parent, bg=DARK_BG, highlightthickness=0,
                                    yscrollcommand=scrollbar.set)
        self._scroll_cv.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self._scroll_cv.yview)

        outer = tk.Frame(self._scroll_cv, bg=DARK_BG)
        self._scroll_win = self._scroll_cv.create_window((0, 0), window=outer, anchor="nw")

        outer.bind("<Configure>",
                   lambda _: self._scroll_cv.configure(
                       scrollregion=self._scroll_cv.bbox("all")))
        self._scroll_cv.bind("<Configure>",
                             lambda e: self._scroll_cv.itemconfig(
                                 self._scroll_win, width=e.width))
        self._scroll_cv.bind_all("<MouseWheel>",
                                 lambda e: self._scroll_cv.yview_scroll(
                                     int(-1 * (e.delta / 120)), "units")
                                 if not self._in_settings else None)

        inner = tk.Frame(outer, bg=DARK_BG)
        inner.pack(fill="both", expand=True, padx=20, pady=14)

        self.gauge_card = self._card(inner)
        self.gauge_card.pack(fill="x", pady=(0, 12))
        self._build_gauge(self.gauge_card)

        self.status_card = self._card(inner)
        self.status_card.pack(fill="x", pady=(0, 12))
        self._build_status_row(self.status_card)

        time_card = self._card(inner)
        time_card.pack(fill="x", pady=(0, 12))
        tk.Label(time_card, text="Time Estimates", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))

        self._charge_row = tk.Frame(time_card, bg=CARD_BG)
        tk.Label(self._charge_row, text="⚡ Time to Full Charge", font=(FONT, 10),
                 bg=CARD_BG, fg=SUBTEXT, width=22, anchor="w").pack(side="left")
        self.charge_time_lbl = tk.Label(self._charge_row, text=CALCULATING,
                                        font=(FONT, 10, "bold"), bg=CARD_BG, fg=TEXT, anchor="w")
        self.charge_time_lbl.pack(side="left")

        self._discharge_row = tk.Frame(time_card, bg=CARD_BG)
        tk.Label(self._discharge_row, text="🔋 Time to Discharge", font=(FONT, 10),
                 bg=CARD_BG, fg=SUBTEXT, width=22, anchor="w").pack(side="left")
        self.discharge_time_lbl = tk.Label(self._discharge_row, text=CALCULATING,
                                           font=(FONT, 10, "bold"), bg=CARD_BG, fg=TEXT, anchor="w")
        self.discharge_time_lbl.pack(side="left")

        tk.Frame(time_card, bg=CARD_BG, height=8).pack()

        cap_card = self._card(inner)
        cap_card.pack(fill="x", pady=(0, 12))
        tk.Label(cap_card, text="Capacity Details", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.design_lbl   = self._info_row(cap_card, "Design Capacity",      "—")
        self.full_lbl     = self._info_row(cap_card, "Full Charge Capacity", "—")
        self.current_lbl  = self._info_row(cap_card, "Current Charge",       "—")
        self.rate_lbl     = self._info_row(cap_card, "Discharge Rate",       "—")
        self.life_est_lbl = self._info_row(cap_card, "Est. Battery Life",    CALCULATING)
        tk.Frame(cap_card, bg=CARD_BG, height=8).pack()

        health_card = self._card(inner)
        health_card.pack(fill="x", pady=(0, 12))
        tk.Label(health_card, text="Battery Health", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.health_lbl     = self._info_row(health_card, "Health Percentage", "—")
        self.health_bar_var = tk.DoubleVar(value=0)
        bar_frame = tk.Frame(health_card, bg=CARD_BG)
        bar_frame.pack(fill="x", padx=16, pady=(4, 12))
        self.health_bar = ttk.Progressbar(
            bar_frame, variable=self.health_bar_var, maximum=100, length=520,
        )
        self.health_bar.pack(fill="x")

        model_card = self._card(inner)
        model_card.pack(fill="x", pady=(0, 12))
        tk.Label(model_card, text="Battery Model Information", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.name_lbl   = self._info_row(model_card, "Battery Name",  "—")
        self.mfr_lbl    = self._info_row(model_card, "Manufacturer",  "—")
        self.serial_lbl = self._info_row(model_card, "Serial Number", "—")
        self.chem_lbl   = self._info_row(model_card, "Chemistry",     "—")
        self.cycle_lbl  = self._info_row(model_card, "Cycle Count",   "—")
        self.devid_lbl  = self._info_row(model_card, "Device ID",     "—")
        tk.Frame(model_card, bg=CARD_BG, height=8).pack()

        style.configure("green.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=GREEN, thickness=14)
        style.configure("yellow.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=YELLOW, thickness=14)
        style.configure("red.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=RED, thickness=14)
        self.health_bar.configure(style="green.Horizontal.TProgressbar")

    def _card(self, parent) -> tk.Frame:
        return tk.Frame(parent, bg=CARD_BG, bd=0, highlightthickness=0)

    def _build_gauge(self, parent):
        self.canvas = tk.Canvas(parent, width=540, height=250,
                                bg=CARD_BG, highlightthickness=0)
        self.canvas.pack(pady=8)

    def _build_status_row(self, parent):
        row = tk.Frame(parent, bg=CARD_BG)
        row.pack(fill="x", padx=16, pady=10)
        self.plug_lbl = tk.Label(row, text="● Plugged In",
                                 font=(FONT, 10, "bold"), bg=CARD_BG, fg=GREEN)
        self.plug_lbl.pack(side="left")

    def _info_row(self, parent, label: str, value: str) -> tk.Label:
        row = tk.Frame(parent, bg=CARD_BG)
        row.pack(fill="x", padx=16, pady=3)
        tk.Label(row, text=label, font=(FONT, 10),
                 bg=CARD_BG, fg=SUBTEXT, width=22, anchor="w").pack(side="left")
        val_lbl = tk.Label(row, text=value, font=(FONT, 10, "bold"),
                           bg=CARD_BG, fg=TEXT, anchor="w")
        val_lbl.pack(side="left")
        return val_lbl

    # ------------------------------------------------------------------ drawing
    def _draw_rrect(self, c, x1, y1, x2, y2, r, fill="", outline="", width=2):
        if fill:
            c.create_rectangle(x1+r, y1,   x2-r, y2,   fill=fill, outline="")
            c.create_rectangle(x1,   y1+r,  x2,   y2-r, fill=fill, outline="")
            c.create_arc(x1,     y1,     x1+2*r, y1+2*r, start=90,  extent=90, fill=fill, outline="")
            c.create_arc(x2-2*r, y1,     x2,     y1+2*r, start=0,   extent=90, fill=fill, outline="")
            c.create_arc(x1,     y2-2*r, x1+2*r, y2,     start=180, extent=90, fill=fill, outline="")
            c.create_arc(x2-2*r, y2-2*r, x2,     y2,     start=270, extent=90, fill=fill, outline="")
        if outline:
            c.create_arc(x1,     y1,     x1+2*r, y1+2*r, start=90,  extent=90, style="arc", outline=outline, width=width)
            c.create_arc(x2-2*r, y1,     x2,     y1+2*r, start=0,   extent=90, style="arc", outline=outline, width=width)
            c.create_arc(x1,     y2-2*r, x1+2*r, y2,     start=180, extent=90, style="arc", outline=outline, width=width)
            c.create_arc(x2-2*r, y2-2*r, x2,     y2,     start=270, extent=90, style="arc", outline=outline, width=width)
            c.create_line(x1+r, y1,  x2-r, y1,  fill=outline, width=width)
            c.create_line(x1+r, y2,  x2-r, y2,  fill=outline, width=width)
            c.create_line(x1,   y1+r, x1,  y2-r, fill=outline, width=width)
            c.create_line(x2,   y1+r, x2,  y2-r, fill=outline, width=width)

    def _draw_gauge(self, pct: float, plugged: bool):
        c = self.canvas
        c.delete("all")
        W = 540
        cx = W // 2

        bw, bh = 110, 200
        bx1, by1 = cx - bw//2, 15
        bx2, by2 = cx + bw//2, 15 + bh
        br = 14

        nw, nh = 46, 13
        nx1, ny1 = cx - nw//2, by1 - nh
        nx2, ny2 = cx + nw//2, by1

        fill_color = GREEN if pct >= 60 else YELLOW if pct >= 20 else RED

        pad     = 5
        inner_h = bh - 2 * pad
        fill_h  = max(0, int(pct / 100 * inner_h))
        fill_y1 = by2 - pad - fill_h
        fill_y2 = by2 - pad

        self._draw_rrect(c, nx1, ny1, nx2, ny2, 5, fill="#4a4a5e")
        self._draw_rrect(c, bx1, by1, bx2, by2, br, fill="#0e0e1c")

        if fill_h > 0:
            c.create_rectangle(bx1 + pad, fill_y1, bx2 - pad, fill_y2,
                               fill=fill_color, outline="")

        self._draw_rrect(c, bx1, by1, bx2, by2, br, outline=TEXT, width=3)

        c.create_text(cx, by1 + bh // 2 - 10, text=f"{pct:.1f}%",
                      font=(FONT, 26, "bold"), fill="#ffffff")

        status = "Charging  ⚡" if plugged else "Discharging"
        c.create_text(cx, by1 + bh // 2 + 18, text=status,
                      font=(FONT, 10), fill="#94a3b8")

    # ------------------------------------------------------------------ data update
    def _update_ui(self, d: dict):
        pct     = d.get("percentage", 0)
        plugged = d.get("power_plugged", False)
        full    = d.get("full_charge_capacity")
        self._draw_gauge(pct, plugged)
        current_mwh = self._update_capacity(d, pct)
        self._record_sample(current_mwh, plugged)
        self._update_status(plugged)
        self._update_time_estimates(current_mwh, full, plugged)
        self._update_rate(current_mwh)
        self._update_health(d.get("health"))
        self._update_model(d)
        self.footer_lbl.config(text=f"Last updated: {time.strftime('%Y-%m-%d  %H:%M:%S')}")

    def _update_status(self, plugged: bool):
        if plugged:
            self.plug_lbl.config(text="● Plugged In", fg=GREEN)
        else:
            self.plug_lbl.config(text="● On Battery", fg=YELLOW)

    def _update_time_estimates(self, current_mwh: float | None, full_mwh: float | None,
                               plugged: bool):
        if plugged:
            self._discharge_row.pack_forget()
            self._charge_row.pack(fill="x", padx=16, pady=3)
            text, color = self._compute_charge_time(current_mwh, full_mwh)
            self.charge_time_lbl.config(text=text, fg=color)
        else:
            self._charge_row.pack_forget()
            self._discharge_row.pack(fill="x", padx=16, pady=3)
            text, color = self._compute_discharge_time(current_mwh)
            self.discharge_time_lbl.config(text=text, fg=color)

    def _update_capacity(self, d: dict, pct: float) -> float | None:
        design = d.get("design_capacity")
        full   = d.get("full_charge_capacity")
        self.design_lbl.config(
            text=f"{design:,} mWh" if design else "N/A (may need admin rights)")
        self.full_lbl.config(text=f"{full:,} mWh" if full else "N/A")
        if full:
            current_mwh = full * pct / 100
            self.current_lbl.config(text=f"{round(current_mwh):,} mWh  ({pct:.1f}%)")
            return current_mwh
        self.current_lbl.config(text=f"{pct:.1f}%")
        return None

    def _record_sample(self, current_mwh: float | None, plugged: bool):
        if current_mwh is None:
            return
        if plugged != self._last_plugged:
            self._samples.clear()
        self._last_plugged = plugged
        self._samples.append((time.monotonic(), current_mwh))

    def _window_rate(self) -> float | None:
        if len(self._samples) < 10:
            return None
        oldest_ts, oldest_mwh = self._samples[0]
        newest_ts, newest_mwh = self._samples[-1]
        elapsed = newest_ts - oldest_ts
        if elapsed < 5:
            return None
        return (oldest_mwh - newest_mwh) / elapsed

    def _compute_charge_time(self, current_mwh: float | None,
                             full_mwh: float | None) -> tuple[str, str]:
        if current_mwh is None or full_mwh is None:
            return CALCULATING, SUBTEXT
        if current_mwh >= full_mwh * 0.99:
            return "Fully charged", GREEN
        rate = self._window_rate()
        if rate is None or rate >= -0.001:
            return CALCULATING, SUBTEXT
        secs = (full_mwh - current_mwh) / abs(rate)
        h, m = divmod(int(secs) // 60, 60)
        return f"{h}h {m}m to full", GREEN

    def _compute_discharge_time(self, current_mwh: float | None) -> tuple[str, str]:
        if current_mwh is None:
            return CALCULATING, SUBTEXT
        rate = self._window_rate()
        if rate is None or rate <= 0.001:
            return CALCULATING, SUBTEXT
        secs = current_mwh / rate
        h, m = divmod(int(secs) // 60, 60)
        color = RED if h == 0 else YELLOW if h < 2 else GREEN
        return f"{h}h {m}m remaining", color

    def _update_rate(self, current_mwh: float | None):
        now_ts = time.monotonic()
        if current_mwh is None:
            self.rate_lbl.config(text="N/A — capacity data unavailable", fg=SUBTEXT)
        elif self._prev_mwh is None or self._prev_ts is None:
            self.rate_lbl.config(text="Measuring… (updates after first refresh)", fg=SUBTEXT)
        else:
            elapsed = now_ts - self._prev_ts
            if elapsed > 0:
                self._apply_rate(self._prev_mwh - current_mwh, elapsed)
        if current_mwh is not None:
            self._prev_mwh = current_mwh
            self._prev_ts  = now_ts

    def _apply_rate(self, delta: float, elapsed: float):
        rate_per_sec  = delta / elapsed
        rate_per_hour = rate_per_sec * 3600
        if abs(rate_per_sec) < 0.0001:
            self.rate_lbl.config(text="Stable (0.0000 mWh/s)", fg=SUBTEXT)
        elif rate_per_sec > 0:
            color = YELLOW if rate_per_sec < 0.05 else RED
            self.rate_lbl.config(
                text=f"▼ {rate_per_sec:.4f} mWh/s  ({rate_per_hour:.1f} mWh/h)", fg=color)
        else:
            self.rate_lbl.config(
                text=f"▲ {abs(rate_per_sec):.4f} mWh/s  ({abs(rate_per_hour):.1f} mWh/h)",
                fg=GREEN)

    def _update_health(self, health: float | None):
        if health is not None:
            self.health_lbl.config(text=f"{health:.1f}%")
            self.health_bar_var.set(min(health, 100))
            if health >= 80:
                self.health_bar.configure(style="green.Horizontal.TProgressbar")
            elif health >= 50:
                self.health_bar.configure(style="yellow.Horizontal.TProgressbar")
            else:
                self.health_bar.configure(style="red.Horizontal.TProgressbar")
        else:
            self.health_lbl.config(text="N/A — run as Administrator for full data")

    def _update_model(self, d: dict):
        self.name_lbl.config(text=d.get("battery_name", "N/A"))
        self.mfr_lbl.config(text=d.get("manufacturer", "N/A"))
        self.serial_lbl.config(text=d.get("serial_number", "N/A"))
        self.chem_lbl.config(text=d.get("chemistry", "Unknown"))
        cycle = d.get("cycle_count")
        self.cycle_lbl.config(text=f"{cycle:,} cycles" if cycle is not None else "N/A")
        self.devid_lbl.config(text=d.get("device_id", "N/A"))
        life = d.get("life_estimate")
        if life:
            self.life_est_lbl.config(text=f"{life}  (all observed drains since OS install)", fg=TEXT)
        elif "life_estimate" in d:
            self.life_est_lbl.config(text="N/A — run as Administrator", fg=SUBTEXT)
        else:
            self.life_est_lbl.config(text=CALCULATING, fg=SUBTEXT)

    def _fast_tick(self):
        with self._wmi_lock:
            d = {**get_psutil_info(), **self._wmi_cache}
        self._data = d
        self._update_ui(d)
        self.root.after(1_000, self._fast_tick)

    def _wmi_tick(self):
        info = {**get_wmi_info(), **get_battery_report_info()}
        with self._wmi_lock:
            self._wmi_cache = info
        self.root.after(30_000, self._schedule_wmi)

    def _schedule_wmi(self):
        threading.Thread(target=self._wmi_tick, daemon=True).start()

    def _start_refresh(self):
        self._schedule_wmi()
        self.root.after(1_000, self._fast_tick)

    def _on_close(self):
        self._settings_panel.cleanup()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = BatteryHealthApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
