# ChargeTimer

Desktop timer for tracking work across charge codes (clients, charge objects, tasks). Python + PySide6 + SQLite. Windows 11 and Linux.

![screenshot](screenshot.png)

Run:
  Windows 11 : double-click run-windows.bat (needs Python 3.9+ from python.org; first run installs Qt, ~1 minute)
  Arch       : sudo pacman -S python   (then ./run-linux.sh)
  Debian     : sudo apt install python3 python3-venv libxcb-cursor0 libegl1   (then ./run-linux.sh)
  Fedora     : sudo dnf install python3 xcb-util-cursor   (then ./run-linux.sh)

Data: one SQLite file
  Windows : %APPDATA%\ChargeTimer\chargetimer.db
  Linux   : ~/.local/share/ChargeTimer/chargetimer.db   (override with CHARGETIMER_DB=/path/file.db)
Back up by copying that file while the app is closed.

First steps: three-dots menu > Manage charge objects > Create (or Upload JSON, see charge_objects.example.json
and charge_objects.schema.json), Manage client objects for clients (0000 = your own company, Prime), then press + (top right) to put a card on the board. Click a task row to start it.
Keys: Esc stops the timer.

Tests: `pip install jsonschema && python -m unittest discover -s tests`

## Settings
Three-dots menu > Settings: light or dark theme, and rounding (behavior: standard, ceiling, floor; to nearest: whole number, 0.5, 0.25, 0.1 hour; default is no rounding). Rounded hours appear next to the exact times, applied per task per day.

## Views
Three-dots menu > Views: **Timer** (cards) or **Week** (a column per day, a row per charge code, day totals in the first row, code totals in the last column, and *Export to CSV*). The first day of the work week is set in Settings (default Monday).

## App icon
The icon is in `chargetimer/assets/`. The running window uses it automatically. To get it in your launcher or taskbar shortcuts: Windows, right-click `install-windows.ps1` > Run with PowerShell (creates Desktop and Start menu shortcuts); Linux, run `./install-linux.sh`.

## Standalone builds (no Python needed)
GitHub Actions builds `ChargeTimer-windows-x64.zip` and `ChargeTimer-linux-x86_64.tar.gz` on every push (Actions tab > latest run > Artifacts) and attaches them to a release when you push a tag like `v1.0.0`.
- **Windows:** unzip, run `ChargeTimer.exe`; run `install-shortcuts.ps1` (right-click > Run with PowerShell) for Desktop/Start menu shortcuts.
- **Linux:** `tar xzf ChargeTimer-linux-x86_64.tar.gz`, run `ChargeTimer/ChargeTimer`, or `ChargeTimer/install.sh` to add it to your app menu.
Build locally with `pip install pyinstaller && pyinstaller --noconfirm ChargeTimer.spec`.
