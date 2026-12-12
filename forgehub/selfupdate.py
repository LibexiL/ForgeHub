"""ForgeHub updating itself.

A running exe can't overwrite itself on Windows, so ForgeHub downloads the new
build, writes a small script that waits for ForgeHub to exit, copies the new
files over the old ones and starts ForgeHub again, then quits.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import HUB_REPO, __version__
from .config import data_dir, downloads_dir
from .github import GitHub, Release
from .installer import InstallError, is_newer, pick_asset, safe_extract
from .system import is_frozen

ASSET_PATTERNS = ["ForgeHub*win*.zip", "ForgeHub*.zip"]


def latest(gh: GitHub, include_prereleases: bool = False) -> Release | None:
    rels = gh.releases(HUB_REPO, include_prereleases)
    return rels[0] if rels else None


def update_available(release: Release | None) -> bool:
    return bool(release) and is_newer(release.tag, __version__)


def can_self_update() -> bool:
    return sys.platform == "win32" and is_frozen()


def prepare(release: Release, gh: GitHub,
            progress: Callable[[str, int, int], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> Path:
    """Download and unpack the update; returns the script that applies it."""
    picked = pick_asset(release.assets, ASSET_PATTERNS, "zip")
    if not picked:
        raise InstallError(f"ForgeHub {release.tag} has no Windows zip to update from.")
    asset, _ = picked
    report = progress or (lambda *_: None)
    pkg = downloads_dir() / f"forgehub-{asset.name}"
    gh.download(asset, pkg, lambda d, t: report("Downloading", d, t), cancelled)

    staging = data_dir() / "update" / "staging"
    if staging.exists():
        import shutil
        shutil.rmtree(staging, ignore_errors=True)
    report("Unpacking", 0, 0)
    safe_extract(pkg, staging)
    pkg.unlink(missing_ok=True)
    if not (staging / Path(sys.executable).name).exists() and not list(staging.glob("*.exe")):
        raise InstallError("The update package doesn't contain ForgeHub.exe.")

    app_dir = Path(sys.executable).parent
    exe = Path(sys.executable).name
    log = data_dir() / "update" / "update.log"
    script = data_dir() / "update" / "apply_update.cmd"
    # robocopy /E copies without deleting anything already in the folder.
    script.write_text(
        "@echo off\r\n"
        "chcp 65001 >NUL\r\n"
        f"set PID={os.getpid()}\r\n"
        ":wait\r\n"
        'tasklist /FI "PID eq %PID%" 2>NUL | find "%PID%" >NUL && (timeout /t 1 /nobreak >NUL & goto wait)\r\n'
        f'robocopy "{staging}" "{app_dir}" /E /R:10 /W:1 /NFL /NDL /NP > "{log}"\r\n'
        "if %ERRORLEVEL% GEQ 8 goto start\r\n"
        f'rmdir /s /q "{staging}"\r\n'
        ":start\r\n"
        f'start "" "{app_dir / exe}" --updated\r\n'
        '(goto) 2>nul & del "%~f0"\r\n',
        encoding="utf-8",
    )
    report("Ready", 1, 1)
    return script


def apply(script: Path) -> None:
    """Start the update script. The caller must quit ForgeHub right after."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)
