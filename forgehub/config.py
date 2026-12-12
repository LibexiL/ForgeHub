"""Paths and user settings."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME


def data_dir() -> Path:
    """Where ForgeHub keeps installed apps, caches and settings.

    Windows: %LOCALAPPDATA%\\ForgeHub. Elsewhere (development only): ~/.local/share/ForgeHub.
    FORGEHUB_HOME overrides both, which the tests use.
    """
    override = os.environ.get("FORGEHUB_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def apps_dir() -> Path:
    p = data_dir() / "apps"
    p.mkdir(parents=True, exist_ok=True)
    return p


def downloads_dir() -> Path:
    p = data_dir() / "downloads"
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    p = data_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    """Write atomically so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


@dataclass
class Settings:
    start_with_windows: bool = True
    start_minimized: bool = True
    close_to_tray: bool = True
    check_interval_min: int = 30
    notify_updates: bool = True
    auto_update_hub: bool = False
    show_prereleases: bool = False
    github_token: str = ""
    notified: dict = field(default_factory=dict)  # app id -> last tag we notified about

    @classmethod
    def load(cls) -> "Settings":
        raw = read_json(data_dir() / "settings.json", {})
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        write_json(data_dir() / "settings.json", asdict(self))
