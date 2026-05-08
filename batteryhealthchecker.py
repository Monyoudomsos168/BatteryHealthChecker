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

DARK_BG    = "#1e1e2e"
CARD_BG    = "#2a2a3e"
ACCENT     = "#7c3aed"
TEXT       = "#e2e8f0"
SUBTEXT    = "#94a3b8"
GREEN      = "#22c55e"
YELLOW     = "#eab308"
RED        = "#ef4444"
WHITE      = "#ffffff"

CALCULATING = "Calculating…"
FONT        = "Segoe UI"

CHEM_MAP = {
    1: "Other", 2: "Unknown", 3: "Lead Acid",
    4: "Nickel Cadmium", 5: "Nickel Metal Hydride",
    6: "Lithium-ion", 7: "Zinc Air", 8: "Lithium Polymer",
}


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
        self._samples: deque = deque(maxlen=120)   # (monotonic_ts, mwh) — 2-min window
        self._last_plugged: bool | None = None
        self._build_ui()
        self._start_refresh()

    # ------------------------------------------------------------------ UI build
    def _build_ui(self):
        # ── title bar ──────────────────────────────────────────────────────────
        header = tk.Frame(self.root, bg=ACCENT, height=56)
        header.pack(fill="x")
        tk.Label(
            header, text="⚡  Battery Health Checker",
            font=(FONT, 16, "bold"), bg=ACCENT, fg=WHITE,
        ).pack(side="left", padx=20, pady=14)

        self.live_lbl = tk.Label(
            header, text="● REALTIME",
            font=(FONT, 10, "bold"), bg=ACCENT, fg=GREEN,
        )
        self.live_lbl.pack(side="right", padx=20, pady=14)

        # ── scrollable content area ────────────────────────────────────────────
        container = tk.Frame(self.root, bg=DARK_BG)
        container.pack(fill="both", expand=True)

        style = ttk.Style()
        style.theme_use("default")
        style.configure("Slim.Vertical.TScrollbar",
                        background=ACCENT, troughcolor=CARD_BG,
                        arrowcolor=WHITE, bordercolor=DARK_BG, width=10)

        scrollbar = ttk.Scrollbar(container, orient="vertical",
                                  style="Slim.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")

        self._scroll_cv = tk.Canvas(container, bg=DARK_BG, highlightthickness=0,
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
                                     int(-1 * (e.delta / 120)), "units"))

        # inner padded frame — all cards live here
        outer = tk.Frame(outer, bg=DARK_BG)
        outer.pack(fill="both", expand=True, padx=20, pady=14)

        # Battery gauge card
        self.gauge_card = self._card(outer)
        self.gauge_card.pack(fill="x", pady=(0, 12))
        self._build_gauge(self.gauge_card)

        # Status row
        self.status_card = self._card(outer)
        self.status_card.pack(fill="x", pady=(0, 12))
        self._build_status_row(self.status_card)

        # Time estimates card
        time_card = self._card(outer)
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

        # Capacity details card
        cap_card = self._card(outer)
        cap_card.pack(fill="x", pady=(0, 12))
        tk.Label(cap_card, text="Capacity Details", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.design_lbl     = self._info_row(cap_card, "Design Capacity",       "—")
        self.full_lbl       = self._info_row(cap_card, "Full Charge Capacity",  "—")
        self.current_lbl    = self._info_row(cap_card, "Current Charge",        "—")
        self.rate_lbl       = self._info_row(cap_card, "Discharge Rate",        "—")
        self.life_est_lbl   = self._info_row(cap_card, "Est. Battery Life",     CALCULATING)
        tk.Frame(cap_card, bg=CARD_BG, height=8).pack()

        # Health card
        health_card = self._card(outer)
        health_card.pack(fill="x", pady=(0, 12))
        tk.Label(health_card, text="Battery Health", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.health_lbl     = self._info_row(health_card, "Health Percentage",  "—")
        self.health_bar_var = tk.DoubleVar(value=0)
        bar_frame = tk.Frame(health_card, bg=CARD_BG)
        bar_frame.pack(fill="x", padx=16, pady=(4, 12))
        self.health_bar = ttk.Progressbar(
            bar_frame, variable=self.health_bar_var, maximum=100, length=520,
        )
        self.health_bar.pack(fill="x")

        # Model / info card
        model_card = self._card(outer)
        model_card.pack(fill="x", pady=(0, 12))
        tk.Label(model_card, text="Battery Model Information", font=(FONT, 11, "bold"),
                 bg=CARD_BG, fg=TEXT).pack(anchor="w", padx=16, pady=(12, 4))
        self.name_lbl    = self._info_row(model_card, "Battery Name",    "—")
        self.mfr_lbl     = self._info_row(model_card, "Manufacturer",   "—")
        self.serial_lbl  = self._info_row(model_card, "Serial Number",  "—")
        self.chem_lbl    = self._info_row(model_card, "Chemistry",      "—")
        self.cycle_lbl   = self._info_row(model_card, "Cycle Count",    "—")
        self.devid_lbl   = self._info_row(model_card, "Device ID",      "—")
        tk.Frame(model_card, bg=CARD_BG, height=8).pack()

        # Footer
        self.footer_lbl = tk.Label(
            self.root, text="Last updated: —",
            font=(FONT, 8), bg=DARK_BG, fg=SUBTEXT,
        )
        self.footer_lbl.pack(pady=(0, 8))

        # style progressbar
        style = ttk.Style()
        style.theme_use("default")
        style.configure("green.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=GREEN, thickness=14)
        style.configure("yellow.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=YELLOW, thickness=14)
        style.configure("red.Horizontal.TProgressbar",
                        troughcolor=DARK_BG, background=RED, thickness=14)
        self.health_bar.configure(style="green.Horizontal.TProgressbar")

    def _card(self, parent) -> tk.Frame:
        f = tk.Frame(parent, bg=CARD_BG, bd=0, highlightthickness=0)
        return f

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

        bw, bh = 110, 200          # battery body width / height
        bx1, by1 = cx - bw//2, 15
        bx2, by2 = cx + bw//2, 15 + bh
        br = 14                    # body corner radius

        nw, nh = 46, 13            # terminal nub width / height
        nx1, ny1 = cx - nw//2, by1 - nh
        nx2, ny2 = cx + nw//2, by1

        if pct >= 60:
            fill_color = GREEN
        elif pct >= 20:
            fill_color = YELLOW
        else:
            fill_color = RED

        pad = 5
        inner_h   = bh - 2 * pad
        fill_h    = max(0, int(pct / 100 * inner_h))
        fill_y1   = by2 - pad - fill_h
        fill_y2   = by2 - pad

        # terminal nub
        self._draw_rrect(c, nx1, ny1, nx2, ny2, 5, fill="#4a4a5e")

        # battery body — dark background
        self._draw_rrect(c, bx1, by1, bx2, by2, br, fill="#0e0e1c")

        # fill level (plain rect; corners covered by outline drawn next)
        if fill_h > 0:
            c.create_rectangle(bx1 + pad, fill_y1, bx2 - pad, fill_y2,
                               fill=fill_color, outline="")

        # battery body outline on top (masks fill artifacts at corners)
        self._draw_rrect(c, bx1, by1, bx2, by2, br, outline=TEXT, width=3)

        # percentage text centred inside body
        c.create_text(cx, by1 + bh // 2 - 10, text=f"{pct:.1f}%",
                      font=(FONT, 26, "bold"), fill=WHITE)

        # status text below percentage
        status = "Charging  ⚡" if plugged else "Discharging"
        c.create_text(cx, by1 + bh // 2 + 18, text=status,
                      font=(FONT, 10), fill=SUBTEXT)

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
        self.full_lbl.config(
            text=f"{full:,} mWh" if full else "N/A")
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
            self._samples.clear()          # reset on plug/unplug so stale data doesn't pollute
        self._last_plugged = plugged
        self._samples.append((time.monotonic(), current_mwh))

    def _window_rate(self) -> float | None:
        """Drain rate in mWh/s from the rolling window. Positive = draining, negative = charging."""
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
        if h == 0:
            color = RED
        elif h < 2:
            color = YELLOW
        else:
            color = GREEN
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
                text=f"▼ {rate_per_sec:.4f} mWh/s  ({rate_per_hour:.1f} mWh/h)",
                fg=color)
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

    # fast tick: psutil every 1 s (main thread safe via after())
    def _fast_tick(self):
        with self._wmi_lock:
            d = {**get_psutil_info(), **self._wmi_cache}
        self._data = d
        self._update_ui(d)
        self.root.after(1_000, self._fast_tick)

    # slow tick: WMI + battery report every 30 s in a background thread
    def _wmi_tick(self):
        info = {**get_wmi_info(), **get_battery_report_info()}
        with self._wmi_lock:
            self._wmi_cache = info
        self.root.after(30_000, self._schedule_wmi)

    def _schedule_wmi(self):
        threading.Thread(target=self._wmi_tick, daemon=True).start()

    def _start_refresh(self):
        self._schedule_wmi()          # kick off WMI fetch immediately
        self.root.after(1_000, self._fast_tick)   # start 1-s UI loop


def main():
    root = tk.Tk()
    app = BatteryHealthApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
