# PyInstaller spec: `pyinstaller --noconfirm ChargeTimer.spec` (works on Windows and Linux)
import sys
a = Analysis(["run_chargetimer.py"], datas=[("chargetimer/assets", "chargetimer/assets")],
             excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="ChargeTimer", console=False,
          icon="chargetimer/assets/chargetimer.ico" if sys.platform.startswith("win") else None)
coll = COLLECT(exe, a.binaries, a.datas, name="ChargeTimer")
