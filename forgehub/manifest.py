"""The app list (apps.json).

ForgeHub reads apps.json from the main branch of the ForgeHub repo, so adding
an app to the hub only needs an edit to that file, not a new ForgeHub release.
If GitHub can't be reached it falls back to the last copy it downloaded, then
to the copy bundled with the build.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import MANIFEST_URL
from .config import cache_dir, read_json, write_json

SCHEMA = 1
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
VALID_TYPES = {"auto", "zip", "exe", "installer", "msi"}


@dataclass
class AppEntry:
    id: str
    name: str
    repo: str
    tagline: str = ""
    description: str = ""
    asset: list[str] = field(default_factory=list)   # glob patterns, tried in order
    type: str = "auto"                                # auto | zip | exe | installer | msi
    exe: str = ""                                     # glob for the exe to launch, relative to the install folder
    installer_args: list[str] | None = None           # None = sensible default for the installer kind
    accent: str = "#ff7a29"
    icon: str = ""                                    # optional image URL
    category: str = ""
    registry: str = ""                                # name in Apps & features, when it differs from `name`

    @classmethod
    def from_dict(cls, d: dict) -> "AppEntry":
        app_id = str(d.get("id", "")).strip().lower()
        repo = str(d.get("repo", "")).strip()
        if not _ID_RE.match(app_id):
            raise ValueError(f"bad app id {app_id!r}")
        if not _REPO_RE.match(repo):
            raise ValueError(f"bad repo {repo!r} for {app_id}")
        asset = d.get("asset") or []
        if isinstance(asset, str):
            asset = [asset]
        app_type = str(d.get("type", "auto")).lower()
        if app_type not in VALID_TYPES:
            raise ValueError(f"bad type {app_type!r} for {app_id}")
        entry = cls(
            id=app_id,
            name=str(d.get("name") or app_id),
            repo=repo,
            tagline=str(d.get("tagline", "")),
            description=str(d.get("description", "")),
            asset=[str(a) for a in asset],
            type=app_type,
            exe=str(d.get("exe", "")),
            accent=str(d.get("accent") or "#ff7a29"),
            icon=str(d.get("icon", "")),
            category=str(d.get("category", "")),
            registry=str(d.get("registry", "")),
        )
        if "installer_args" in d:
            entry.installer_args = [str(a) for a in d["installer_args"]]
        return entry


def parse(text: str) -> list[AppEntry]:
    data = json.loads(text)
    if not isinstance(data, dict) or int(data.get("schema", 0)) > SCHEMA:
        raise ValueError("apps.json is from a newer ForgeHub; update ForgeHub to read it")
    apps, seen = [], set()
    for raw in data.get("apps", []):
        if raw.get("hidden"):
            continue
        entry = AppEntry.from_dict(raw)
        if entry.id in seen:
            raise ValueError(f"duplicate app id {entry.id}")
        seen.add(entry.id)
        apps.append(entry)
    return apps


def bundled_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "apps.json"


def load(github=None) -> tuple[list[AppEntry], str]:
    """Return (apps, source) where source is 'online', 'cached' or 'bundled'."""
    cached = cache_dir() / "apps.json"
    if github is not None:
        try:
            text = github.fetch_text(MANIFEST_URL)
            apps = parse(text)
            write_json(cached, json.loads(text))
            return apps, "online"
        except Exception:
            pass
    if cached.exists():
        try:
            return parse(json.dumps(read_json(cached, {}))), "cached"
        except ValueError:
            pass
    return parse(bundled_path().read_text(encoding="utf-8")), "bundled"
