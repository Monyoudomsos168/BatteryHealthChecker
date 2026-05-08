# Battery Health Checker

A Windows desktop app that monitors your laptop battery in real time — health percentage, charge/discharge rate, cycle count, capacity details, and estimated battery life.

Built with Python + Tkinter. No internet connection required.

---

## Features

- Live battery percentage with a visual gauge
- Health percentage (Full Charge Capacity vs Design Capacity)
- Charge and discharge rate (mWh/s)
- Time to full charge or time remaining on battery
- Battery model, manufacturer, serial number, chemistry, cycle count
- Estimated battery life since OS install (requires Administrator)

---

## Requirements (to run from source)

- Windows 10 / 11
- Python 3.10 or newer
- pip packages: `psutil`

Install dependencies:

```
pip install psutil
```

Run the app:

```
python batteryhealthchecker.py
```

> **Tip:** Run as Administrator to unlock full capacity data, cycle count, and estimated battery life.

---

## Build an EXE with PyInstaller

### Step 1 — Install PyInstaller

```
pip install pyinstaller
```

### Step 2 — Build the EXE

Run this command from the project folder:

```
pyinstaller --onefile --windowed --name "BatteryHealthChecker" batteryhealthchecker.py
```

| Flag | What it does |
|---|---|
| `--onefile` | Packages everything into a single `.exe` file |
| `--windowed` | Hides the console window (GUI-only app) |
| `--name` | Sets the output file name |

### Step 3 — Find the EXE

After the build finishes, the EXE is in:

```
dist\BatteryHealthChecker.exe
```

---

## Export and Run the EXE on Another Laptop

> **The EXE is fully self-contained.** Python does NOT need to be installed on the target machine. Just copy the `.exe` and double-click it — that's it.

### What to copy

You only need to copy the single file:

```
dist\BatteryHealthChecker.exe
```

### Requirements on the target machine

- Windows 10 or Windows 11
- Nothing else — no Python, no pip, no extra installs

### Steps

1. Copy `BatteryHealthChecker.exe` to the target laptop (USB drive, shared folder, email, etc.)
2. Double-click the EXE to run it
3. If Windows SmartScreen shows a warning, click **More info** → **Run anyway**
4. For full battery data (health %, cycle count, battery life estimate), right-click the EXE and select **Run as administrator**

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Health / cycle count shows N/A | Run as Administrator |
| SmartScreen blocks the EXE | Click "More info" → "Run anyway" |
| Antivirus flags the EXE | Add an exception; PyInstaller-built EXEs are sometimes flagged as false positives |
| Black window / crash on startup | Make sure you are on Windows 10/11 — the app uses WMI and PowerShell |
