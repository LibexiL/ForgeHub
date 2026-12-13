"""Find apps that are already installed on this PC.

Apps installed with a normal installer (Inno Setup, NSIS/electron-builder,
Velopack, MSI) register themselves under Windows' "Apps & features" list in
the registry, with their version and folder. ForgeHub reads that list, so it
sees apps installed before ForgeHub existed, and stays right when an app
updates itself.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from .installer import Installed, resolve_exe
from .manifest import AppEntry

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
FIELDS = ("DisplayName", "DisplayVersion", "InstallLocation", "DisplayIcon", "UninstallString",
          "QuietUninstallString", "Publisher")


def registry_entries() -> list[dict]:
    """Every program in Apps & features, for this user and the whole machine."""
    if sys.platform != "win32":
        return []
    import winreg

    out, seen = [], set()
    roots = [(winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
             (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)]
    for root, view in roots:
        try:
            base = winreg.OpenKey(root, UNINSTALL_KEY, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with base:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(base, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(base, name) as k:
                        entry = {"key": name, "scope": "user" if root == winreg.HKEY_CURRENT_USER else "machine"}
                        for f in FIELDS:
                            try:
                                val, _ = winreg.QueryValueEx(k, f)
                                entry[f] = str(val)
                            except OSError:
                                entry[f] = ""
                except OSError:
                    continue
                ident = (entry["scope"], name.lower())
                if entry["DisplayName"] and ident not in seen:
                    seen.add(ident)
                    out.append(entry)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def matches(app: AppEntry, entry: dict) -> bool:
    """Does this Apps & features entry belong to the app?

    Installers name entries like "RadarForge", "RadarForge version 1.32.0" (Inno) or
    "MusicForge 0.2.2" (electron-builder), so match the app's name followed by nothing,
    a version or "version".
    """
    display = entry.get("DisplayName", "").strip()
    names = [app.registry] if app.registry else [app.name]
    for name in names:
        if display.lower() == name.lower():
            return True
        m = re.match(re.escape(name) + r"(?:\s+(?:version\s+)?v?\d[\w.\-]*)?\s*(?:\(.*\))?$", display, re.I)
        if m:
            return True
    return False


def _strip_icon(value: str) -> str:
    value = value.strip().strip('"')
    return re.sub(r",\s*-?\d+$", "", value).strip('"')


def split_command(cmd: str) -> tuple[str, str]:
    """Split an UninstallString into (program, arguments)."""
    cmd = cmd.strip()
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        if end > 0:
            return cmd[1:end], cmd[end + 1:].strip()
    m = re.match(r"(.+?\.exe)\b(.*)$", cmd, re.I)
    if m:
        return m.group(1), m.group(2).strip()
    return cmd, ""


def _tag(version: str, display: str) -> str:
    v = version.strip()
    if not v:
        m = re.search(r"\d+(?:\.\d+)+", display)
        v = m.group(0) if m else ""
    if v and v[0].isdigit():
        v = "v" + v
    return v or "unknown"


def from_entry(app: AppEntry, entry: dict) -> Installed | None:
    folder = entry.get("InstallLocation", "").strip().strip('"')
    icon = _strip_icon(entry.get("DisplayIcon", ""))
    uninstall = entry.get("UninstallString", "")
    if not folder:
        for candidate in (icon, split_command(uninstall)[0]):
            if candidate and Path(candidate).suffix.lower() in (".exe", ".ico"):
                folder = str(Path(candidate).parent)
                break
    if not folder or not Path(folder).is_dir():
        return None

    exe = None
    if icon.lower().endswith(".exe") and Path(icon).exists() and not re.match(r"(unins|uninstall|update)", Path(icon).name, re.I):
        exe = Path(icon)
    if exe is None:
        exe = resolve_exe(app, Path(folder))
    return Installed(
        tag=_tag(entry.get("DisplayVersion", ""), entry.get("DisplayName", "")),
        path=folder,
        exe=str(exe) if exe else "",
        kind="system",
        asset="",
        installed_at=0.0,
        uninstall=entry.get("QuietUninstallString") or uninstall,
    )


def scan(apps: list[AppEntry], entries: list[dict] | None = None) -> dict[str, Installed]:
    entries = registry_entries() if entries is None else entries
    found: dict[str, Installed] = {}
    for app in apps:
        for entry in entries:
            if matches(app, entry):
                inst = from_entry(app, entry)
                if inst:
                    found[app.id] = inst
                    break
    return found


def version_from_path(exe: Path) -> str:
    """Guess a version from folder or file names like RadarForge-v1.32.0-win64."""
    for part in [exe.stem, *[p.name for p in list(exe.parents)[:3]]]:
        m = re.search(r"v?(\d+\.\d+(?:\.\d+)*)", part)
        if m:
            return "v" + m.group(1)
    return ""
