"""Install, update, uninstall and launch apps from their GitHub releases."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable

from packaging.version import InvalidVersion, Version

from .config import apps_dir, data_dir, downloads_dir, read_json, write_json
from .github import Asset, GitHub, Release
from .manifest import AppEntry

IS_WINDOWS = sys.platform == "win32"


class InstallError(Exception):
    pass


class AppInUse(InstallError):
    pass


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------
def parse_version(tag: str) -> Version | None:
    m = re.search(r"\d+(\.\d+)*([._-]?(a|b|rc|alpha|beta|pre|dev)[._-]?\d*)?", tag or "", re.I)
    if not m:
        return None
    try:
        return Version(m.group(0))
    except InvalidVersion:
        return None


def is_newer(latest_tag: str, installed_tag: str) -> bool:
    if not latest_tag or latest_tag == installed_tag:
        return False
    a, b = parse_version(latest_tag), parse_version(installed_tag)
    if a is not None and b is not None:
        return a > b
    return True  # tags we can't compare: any different tag counts as an update


# ---------------------------------------------------------------------------
# Picking the Windows download from a release
# ---------------------------------------------------------------------------
_SKIP_EXT = (".apk", ".aab", ".appimage", ".deb", ".rpm", ".dmg", ".pkg", ".tar.gz", ".tgz",
             ".tar.xz", ".sha256", ".sha512", ".sig", ".asc", ".txt", ".md", ".blockmap", ".yml", ".json", ".flatpak", ".snap")
_SKIP_WORDS = re.compile(r"(linux|ubuntu|debian|fedora|mac|macos|darwin|osx|android|source|src|symbols|pdb|debug)", re.I)
# Installers first: they put the app where it expects to live, add Start menu shortcuts and keep
# working with the app's own updater. Portable builds are the fallback.
_KIND_RANK = {"installer": 3, "msi": 2, "zip": 1, "exe": 0}


def asset_kind(name: str) -> str | None:
    low = name.lower()
    if low.endswith(".zip"):
        return "zip"
    if low.endswith(".msi"):
        return "msi"
    if low.endswith(".exe"):
        return "installer" if re.search(r"setup|install", low) else "exe"
    return None


def pick_asset(assets: list[Asset], patterns: list[str] | None = None, kind: str = "auto") -> tuple[Asset, str] | None:
    """Choose the asset ForgeHub should install, and how to install it."""
    def forced(a: Asset) -> str | None:
        k = asset_kind(a.name)
        if kind != "auto" and k is not None:
            return kind
        return k

    for pat in patterns or []:
        for a in assets:
            if fnmatch.fnmatch(a.name.lower(), pat.lower()):
                k = forced(a)
                if k:
                    return a, k

    best, best_score = None, None
    for a in assets:
        low = a.name.lower()
        if low.endswith(_SKIP_EXT) or (_SKIP_WORDS.search(low) and "win" not in low):
            continue
        k = asset_kind(a.name)
        if k is None or (kind != "auto" and k != kind):
            continue
        score = _KIND_RANK[k] * 10
        if "win" in low:
            score += 5
        if re.search(r"x64|amd64|win64|x86_64", low):
            score += 2
        if re.search(r"arm64|aarch64", low):
            score -= 8
        if "portable" in low:
            score += 1
        if best_score is None or score > best_score:
            best, best_score = (a, k), score
    return best


# ---------------------------------------------------------------------------
# Installed state
# ---------------------------------------------------------------------------
@dataclass
class Installed:
    tag: str
    path: str
    exe: str
    kind: str
    asset: str
    installed_at: float
    package: str = ""    # kept MSI, for uninstalling
    uninstall: str = ""  # the app's own uninstall command (kind "system")

    def exists(self) -> bool:
        return bool(self.path) and Path(self.path).exists()


_state_lock = threading.Lock()


class State:
    """installed.json. Writes go through put/remove, which re-read the file under a lock,
    so two installs finishing at once can't overwrite each other's entry."""

    def __init__(self):
        self.path = data_dir() / "installed.json"
        self.apps: dict[str, Installed] = self._read()

    def _read(self) -> dict[str, Installed]:
        apps = {}
        for k, v in read_json(self.path, {}).items():
            try:
                apps[k] = Installed(**v)
            except TypeError:
                continue
        return apps

    def put(self, app_id: str, inst: Installed | None) -> None:
        with _state_lock:
            apps = self._read()
            if inst is None:
                apps.pop(app_id, None)
            else:
                apps[app_id] = inst
            write_json(self.path, {k: asdict(v) for k, v in apps.items()})
            self.apps = apps

    def get(self, app_id: str) -> Installed | None:
        inst = self.apps.get(app_id)
        if inst and not inst.exists():
            return None
        return inst


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_NOT_THE_APP = re.compile(r"^(unins\d*|uninstall.*|.*setup.*|.*installer.*|crashpad.*|.*crash.?handler.*|"
                          r"vc_?redist.*|dotnet.*|createdump|update|squirrel|elevate|notification_helper)\.exe$", re.I)


def resolve_exe(app: AppEntry, folder: Path) -> Path | None:
    if app.exe:
        expanded = os.path.expandvars(app.exe)
        p = Path(expanded)
        if p.is_absolute():
            return p if p.exists() else None
        pattern = expanded.replace("\\", "/")
        matches = sorted(folder.glob(pattern)) or sorted(folder.rglob(pattern))
        matches = [m for m in matches if m.is_file()]
        if matches:
            return min(matches, key=lambda m: len(m.parts))
    candidates = [p for p in folder.rglob("*.exe") if p.is_file() and not _NOT_THE_APP.match(p.name)]
    if not candidates:
        return None
    want = re.sub(r"[^a-z0-9]", "", app.name.lower())

    def rank(p: Path):
        stem = re.sub(r"[^a-z0-9]", "", p.stem.lower())
        named = 0 if (want and (want in stem or stem in want)) else 1
        return (named, len(p.relative_to(folder).parts), -p.stat().st_size)

    return min(candidates, key=rank)


def safe_extract(zip_path: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = PurePosixPath(info.filename.replace("\\", "/"))
            if name.is_absolute() or ".." in name.parts:
                raise InstallError(f"Refusing unsafe path in archive: {info.filename}")
            target = (dest / Path(*name.parts)).resolve() if name.parts else root
            if root not in target.parents and target != root:
                raise InstallError(f"Refusing unsafe path in archive: {info.filename}")
        zf.extractall(dest)
    # If everything sits in one top-level folder, lift it up.
    entries = list(dest.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        tmp = dest.parent / (dest.name + ".flatten")
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        inner.rename(tmp)
        dest.rmdir()
        tmp.rename(dest)


# Files a portable app may have written next to itself. They're carried over on update
# when the new version doesn't ship a file of the same name.
KEEP_PATTERNS = ["*.ini", "*.cfg", "*.conf", "*.json", "*.db", "*.sqlite", "*.sqlite3", "*.toml", "*.yaml", "*.yml",
                 "data/**", "config/**", "configs/**", "settings/**", "userdata/**", "profiles/**", "saves/**", "logs/**"]


def carry_over_user_files(old: Path, new: Path) -> None:
    for f in old.rglob("*"):
        if not f.is_file():
            continue
        rel = f.relative_to(old).as_posix()
        if not any(fnmatch.fnmatch(rel.lower(), p) or fnmatch.fnmatch(f.name.lower(), p) for p in KEEP_PATTERNS):
            continue
        dst = new / rel
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)


def _rename_or_in_use(src: Path, dst: Path, app_name: str) -> None:
    for attempt in range(5):
        try:
            src.rename(dst)
            return
        except PermissionError:
            if attempt == 4:
                raise AppInUse(f"{app_name} is running or one of its files is open. Close it and try again.")
            time.sleep(0.6)


def _run(cmd: list[str] | str, what: str) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, creationflags=flags, timeout=30 * 60)
    except FileNotFoundError as e:
        raise InstallError(f"Couldn't start the {what}: {e}") from e
    except subprocess.TimeoutExpired as e:
        raise InstallError(f"The {what} took more than 30 minutes and was stopped") from e
    # 3010 = success, reboot required (MSI)
    if proc.returncode not in (0, 3010):
        raise InstallError(f"The {what} exited with code {proc.returncode}")


def _rmtree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------------------
# Install / update / uninstall / launch
# ---------------------------------------------------------------------------
# Inno Setup flags (the most common installer for small Windows apps); NSIS installers need
# "installer_args": ["/S", "/D={dir}"] in apps.json.
# The installer picks the folder itself (its previous one when updating). Add "/DIR={dir}" in
# apps.json to install into ForgeHub's own folder instead.
INNO_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CLOSEAPPLICATIONS"]
MSI_ARGS = ["/passive", "/norestart"]

Progress = Callable[[str, int, int], None]  # (stage, done, total)


def install(app: AppEntry, release: Release, gh: GitHub, state: State,
            progress: Progress | None = None, cancelled: Callable[[], bool] | None = None) -> Installed:
    picked = pick_asset(release.assets, app.asset, app.type)
    if not picked:
        raise InstallError(f"{release.tag} of {app.name} has no Windows download (.zip, .exe or .msi).")
    asset, kind = picked
    report = progress or (lambda *_: None)

    safe_tag = re.sub(r"[^\w.-]", "_", release.tag)
    pkg = downloads_dir() / f"{app.id}-{safe_tag}-{asset.name}"
    report("Downloading", 0, asset.size)
    gh.download(asset, pkg, lambda d, t: report("Downloading", d, t), cancelled)

    target = apps_dir() / app.id
    report("Installing", 0, 0)
    previous = state.apps.get(app.id)

    if kind in ("zip", "exe"):
        staging = apps_dir() / f"{app.id}.new"
        _rmtree(staging)
        if kind == "zip":
            try:
                safe_extract(pkg, staging)
            except zipfile.BadZipFile as e:
                _rmtree(staging)
                raise InstallError(f"{asset.name} isn't a valid zip file") from e
        else:
            staging.mkdir(parents=True)
            shutil.copy2(pkg, staging / asset.name)
        if target.exists():
            old = apps_dir() / f"{app.id}.old"
            _rmtree(old)
            _rename_or_in_use(target, old, app.name)
            try:
                carry_over_user_files(old, staging)
                staging.rename(target)
            except Exception:
                old.rename(target)  # put the working version back
                _rmtree(staging)
                raise
            _rmtree(old)
        else:
            staging.rename(target)
        pkg.unlink(missing_ok=True)
        package = ""
    else:  # installer or msi: the app's own installer does the work
        args = app.installer_args or (INNO_ARGS if kind == "installer" else MSI_ARGS)
        if any("{dir}" in a for a in args):
            target.mkdir(parents=True, exist_ok=True)
        args = [a.replace("{dir}", str(target)) for a in args]
        cmd = [str(pkg), *args] if kind == "installer" else ["msiexec", "/i", str(pkg), *args]
        _run(cmd, f"{app.name} installer")
        pkg.unlink(missing_ok=True)
        from .detect import scan
        found = None
        for _ in range(10):  # some installers finish registering a moment after they exit
            found = scan([app]).get(app.id)
            if found:
                break
            time.sleep(0.5)
        if found:
            # Windows' Apps & features list is now the record of this install.
            state.put(app.id, None)
            if previous and previous.package:
                Path(previous.package).unlink(missing_ok=True)
            report("Done", 1, 1)
            return found
        if not target.exists() or not resolve_exe(app, target):
            raise InstallError(f"The {app.name} installer finished, but ForgeHub couldn't find {app.name} in "
                               "Apps & features afterwards. If it's installed, set \"registry\" for it in apps.json.")
        package = ""

    exe = resolve_exe(app, target)
    inst = Installed(tag=release.tag, path=str(target), exe=str(exe) if exe else "", kind=kind,
                     asset=asset.name, installed_at=time.time(), package=package)
    state.put(app.id, inst)
    report("Done", 1, 1)
    return inst


def quiet_uninstall_command(cmd: str) -> str:
    """Add the usual silent switch to an app's uninstall command."""
    from .detect import split_command
    prog, args = split_command(cmd)
    name = PureWindowsPath(prog).name.lower()
    low = args.lower()
    if name.startswith("uninstall"):  # NSIS / electron-builder
        if not re.search(r"(^|\s)/s(\s|$)", low):
            args += " /S"
    elif re.match(r"unins\d+\.exe$", name):  # Inno Setup
        if "/verysilent" not in low:
            args += " /VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
    elif name == "msiexec.exe":
        args = re.sub(r"/i\b", "/X", args, flags=re.I)
        if "/q" not in low and "/passive" not in low:
            args += " /passive"
    return f'"{prog}" {args.strip()}'.strip()


def _uninstall_system(app: AppEntry, inst: Installed) -> None:
    if not inst.uninstall:
        raise InstallError(f"Windows has no uninstaller listed for {app.name}. Remove it from Settings > Apps.")
    _run(quiet_uninstall_command(inst.uninstall) if IS_WINDOWS else inst.uninstall, f"{app.name} uninstaller")
    from .detect import scan
    for _ in range(60):  # NSIS uninstallers hand off to a copy of themselves and return early
        if not scan([app]).get(app.id):
            return
        time.sleep(0.5)
    raise InstallError(f"{app.name}'s uninstaller finished, but {app.name} is still listed in Apps & features.")


def uninstall(app: AppEntry, state: State, inst: Installed | None = None) -> None:
    inst = inst or state.apps.get(app.id)
    if not inst:
        return
    if inst.kind == "system":
        _uninstall_system(app, inst)
        state.put(app.id, None)
        return
    if inst.kind == "external":
        state.put(app.id, None)  # only forget it; the files are the user's
        return
    path = Path(inst.path)
    if inst.kind == "installer" and path.exists():
        inno = sorted(path.glob("unins*.exe"))
        nsis = sorted(path.glob("[Uu]ninstall*.exe"))
        if inno:
            _run([str(inno[-1]), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], f"{app.name} uninstaller")
        elif nsis:
            _run([str(nsis[0]), "/S"], f"{app.name} uninstaller")
    elif inst.kind == "msi" and inst.package and Path(inst.package).exists():
        _run(["msiexec", "/x", inst.package, "/passive", "/norestart"], f"{app.name} uninstaller")
        Path(inst.package).unlink(missing_ok=True)

    if path.exists() and path.parent.resolve() == apps_dir().resolve():
        trash = apps_dir() / f"{app.id}.del"
        _rmtree(trash)
        _rename_or_in_use(path, trash, app.name)
        _rmtree(trash)
    state.put(app.id, None)


def adopt(app: AppEntry, exe: Path, tag: str, state: State) -> Installed:
    """Record a copy the user already has (a portable build ForgeHub didn't install)."""
    inst = Installed(tag=tag, path=str(exe.parent), exe=str(exe), kind="external", asset="", installed_at=time.time())
    state.put(app.id, inst)
    return inst


def launch(app: AppEntry, inst: Installed) -> None:
    exe = Path(inst.exe) if inst.exe else resolve_exe(app, Path(inst.path))
    if not exe or not exe.exists():
        raise InstallError(f"Couldn't find {app.name}'s program file. Try reinstalling it.")
    flags = 0
    if IS_WINDOWS:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=flags, close_fds=True)


def open_folder(path: str) -> None:
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", path])
