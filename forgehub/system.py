"""Windows integration: start with Windows."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "ForgeHub"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def launch_command(*extra: str) -> str:
    if is_frozen():
        parts = [sys.executable]
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        parts = [str(pyw if pyw.exists() else sys.executable), "-m", "forgehub"]
    return " ".join(p if p.startswith("-") else f'"{p}"' for p in [*parts, *extra])


def set_start_with_windows(enabled: bool) -> bool:
    """Returns True if the setting was applied (only possible on Windows)."""
    if sys.platform != "win32":
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, launch_command("--tray"))
        else:
            try:
                winreg.DeleteValue(key, VALUE)
            except FileNotFoundError:
                pass
    return True
