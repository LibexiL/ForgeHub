"""The controller between the UI and the install/update logic."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from PySide6.QtCore import QObject, QTimer, Signal

from . import detect, manifest, selfupdate
from .config import Settings, cache_dir
from .github import GitHub, Release
from .installer import AppInUse, Installed, State, adopt, install, is_newer, launch, uninstall
from .manifest import AppEntry
from .workers import Worker, start

NOT_INSTALLED, INSTALLED, UPDATE, BUSY, UNAVAILABLE = "not_installed", "installed", "update", "busy", "unavailable"


@dataclass
class Job:
    worker: Worker
    stage: str = "Starting"
    done: int = 0
    total: int = 0


class Hub(QObject):
    apps_changed = Signal()
    app_changed = Signal(str)
    checking_changed = Signal(bool)
    hub_update = Signal(object)        # Release or None
    notify = Signal(str, str)          # title, text (tray notification)
    error = Signal(str, str)           # title, text (dialog)
    quit_requested = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.gh = GitHub(settings.github_token)
        self.state = State()
        self.apps: list[AppEntry] = []
        self.releases: dict[str, list[Release]] = {}
        self.errors: dict[str, str] = {}
        self.jobs: dict[str, Job] = {}
        self.icons: dict[str, str] = {}
        self.manifest_source = ""
        self.last_checked: float | None = None
        self.last_error = ""
        self.hub_release: Release | None = None
        self.checking = False
        self.system: dict[str, Installed] = {}  # found in Windows' Apps & features

        # Show what we know right away (cached/bundled list), then check online.
        try:
            self.apps, self.manifest_source = manifest.load(None)
        except Exception as e:
            self.last_error = str(e)
        self.rescan()
        for app in self.apps:  # icons downloaded on an earlier run show right away
            if app.icon and self._icon_path(app).exists():
                self.icons[app.id] = str(self._icon_path(app))

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.apply_interval()

    # -- queries ------------------------------------------------------------
    def app(self, app_id: str) -> AppEntry | None:
        return next((a for a in self.apps if a.id == app_id), None)

    def installed(self, app_id: str) -> Installed | None:
        managed, system = self.state.get(app_id), self.system.get(app_id)
        if managed and managed.kind in ("zip", "exe", "external"):
            return managed
        # Apps that came from an installer: Windows' own record is the truth (it also catches
        # apps that updated themselves).
        return system or managed

    def rescan(self) -> None:
        """Re-read which apps Windows lists as installed (fast: a registry read)."""
        try:
            self.system = detect.scan(self.apps)
        except Exception:
            self.system = {}

    def latest(self, app_id: str) -> Release | None:
        rels = self.releases.get(app_id) or []
        return rels[0] if rels else None

    def status(self, app_id: str) -> str:
        if app_id in self.jobs:
            return BUSY
        inst, latest = self.installed(app_id), self.latest(app_id)
        if inst:
            return UPDATE if latest and is_newer(latest.tag, inst.tag) else INSTALLED
        return NOT_INSTALLED if latest else UNAVAILABLE

    def updates(self) -> list[AppEntry]:
        return [a for a in self.apps if self.status(a.id) == UPDATE]

    # -- checking -----------------------------------------------------------
    def apply_interval(self) -> None:
        self.timer.start(max(5, int(self.settings.check_interval_min)) * 60 * 1000)

    def set_token(self, token: str) -> None:
        self.gh.set_token(token)

    def check(self) -> None:
        if self.checking:
            return
        self.checking = True
        self.checking_changed.emit(True)
        w = Worker(self._check_blocking, self.settings.show_prereleases)
        w.signals.finished.connect(self._check_done)
        w.signals.failed.connect(lambda e: self._check_done({"error": str(e)}))
        start(w)

    def _check_blocking(self, prereleases: bool) -> dict:
        out: dict = {"releases": {}, "errors": {}, "icons": {}}
        try:
            out["apps"], out["source"] = manifest.load(self.gh)
        except Exception as e:
            out["apps"], out["source"] = self.apps, self.manifest_source
            out["error"] = f"Couldn't load the app list: {e}"
        for app in out["apps"]:
            try:
                out["releases"][app.id] = self.gh.releases(app.repo, prereleases)
            except Exception as e:
                out["errors"][app.id] = str(e)
            if app.icon:
                path = self._fetch_icon(app)
                if path:
                    out["icons"][app.id] = path
        try:
            out["system"] = detect.scan(out["apps"])
        except Exception:
            out["system"] = {}
        try:
            out["hub"] = selfupdate.latest(self.gh, prereleases)
        except Exception:
            out["hub"] = None
        return out

    @staticmethod
    def _icon_path(app: AppEntry) -> Path:
        name = hashlib.sha1(app.icon.encode()).hexdigest()[:16] + Path(app.icon.split("?")[0]).suffix[:5]
        return cache_dir() / "icons" / name

    def _fetch_icon(self, app: AppEntry) -> str | None:
        path = self._icon_path(app)
        if path.exists() and time.time() - path.stat().st_mtime < 3 * 24 * 3600:
            return str(path)
        try:
            r = requests.get(app.icon, timeout=10)
            if r.ok and len(r.content) < 2_000_000:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(r.content)
                return str(path)
        except requests.RequestException:
            pass
        return str(path) if path.exists() else None

    def _check_done(self, out: dict) -> None:
        self.checking = False
        if "apps" in out:
            self.apps = out["apps"]
            self.manifest_source = out.get("source", "")
            self.releases.update(out["releases"])
            self.errors = out["errors"]
            self.icons.update(out["icons"])
            self.system = out.get("system", {})
            self.last_checked = time.time()
        rate = next((e for e in self.errors.values() if "rate limit" in e.lower()), "")
        self.last_error = out.get("error") or rate
        self.checking_changed.emit(False)
        self.apps_changed.emit()
        self._notify_new_updates()

        hub_rel = out.get("hub")
        if selfupdate.update_available(hub_rel):
            self.hub_release = hub_rel
            self.hub_update.emit(hub_rel)
            if self.settings.auto_update_hub and selfupdate.can_self_update() and not self.jobs:
                self.update_hub()
        else:
            self.hub_release = None
            self.hub_update.emit(None)

    def _notify_new_updates(self) -> None:
        if not self.settings.notify_updates:
            return
        fresh = []
        for app in self.updates():
            tag = self.latest(app.id).tag
            if self.settings.notified.get(app.id) != tag:
                fresh.append(f"{app.name} {tag}")
                self.settings.notified[app.id] = tag
        if fresh:
            self.settings.save()
            title = "Update available" if len(fresh) == 1 else f"{len(fresh)} updates available"
            self.notify.emit(title, ", ".join(fresh))

    # -- actions ------------------------------------------------------------
    def _run_job(self, app_id: str, fn, *args, done_msg: str = "") -> None:
        if app_id in self.jobs:
            return
        w = Worker(fn, *args, with_progress=True)
        self.jobs[app_id] = Job(w)

        def on_progress(stage, done, total):
            job = self.jobs.get(app_id)
            if job:
                job.stage, job.done, job.total = stage, int(done or 0), int(total or 0)
                self.app_changed.emit(app_id)

        def on_done(_):
            self.jobs.pop(app_id, None)
            self.state = State()
            self.rescan()
            self.app_changed.emit(app_id)
            self.apps_changed.emit()
            if done_msg:
                self.notify.emit(done_msg, "")

        def on_fail(e):
            self.jobs.pop(app_id, None)
            self.state = State()
            self.rescan()
            self.app_changed.emit(app_id)
            self.apps_changed.emit()
            if "cancelled" not in str(e).lower():
                app = self.app(app_id)
                self.error.emit(f"{app.name if app else app_id}", str(e))

        w.signals.progress.connect(on_progress)
        w.signals.finished.connect(on_done)
        w.signals.failed.connect(on_fail)
        self.app_changed.emit(app_id)
        start(w)

    def install(self, app_id: str) -> None:
        app, rel = self.app(app_id), self.latest(app_id)
        if not app or not rel:
            return
        verb = "updated" if self.installed(app_id) else "installed"

        def job(progress=None, cancelled=None):
            return install(app, rel, self.gh, State(), progress, cancelled)
        self._run_job(app_id, job, done_msg=f"{app.name} {rel.tag} {verb}")

    def update_all(self) -> None:
        for app in self.updates():
            self.install(app.id)

    def uninstall(self, app_id: str) -> None:
        app = self.app(app_id)
        if not app:
            return

        inst = self.installed(app_id)

        def job(progress=None, cancelled=None):
            progress("Uninstalling", 0, 0)
            uninstall(app, State(), inst)
        self._run_job(app_id, job)

    def adopt(self, app_id: str, exe: str, tag: str) -> None:
        """Mark a copy the user already has as installed."""
        app = self.app(app_id)
        if not app:
            return
        adopt(app, Path(exe), tag, self.state)
        self.state = State()
        self.app_changed.emit(app_id)
        self.apps_changed.emit()

    def cancel(self, app_id: str) -> None:
        job = self.jobs.get(app_id)
        if job:
            job.worker.cancel()

    def launch(self, app_id: str) -> None:
        app, inst = self.app(app_id), self.installed(app_id)
        if not app or not inst:
            return
        try:
            launch(app, inst)
        except Exception as e:
            self.error.emit(app.name, str(e))

    def update_hub(self) -> None:
        rel = self.hub_release
        if not rel or "__hub__" in self.jobs:
            return
        if not selfupdate.can_self_update():
            self.error.emit("ForgeHub", "ForgeHub can only update itself when running as the installed Windows app.")
            return

        def job(progress=None, cancelled=None):
            return selfupdate.prepare(rel, self.gh, progress, cancelled)

        w = Worker(job, with_progress=True)
        self.jobs["__hub__"] = Job(w)

        def done(script):
            self.jobs.pop("__hub__", None)
            selfupdate.apply(script)
            self.quit_requested.emit()

        def fail(e):
            self.jobs.pop("__hub__", None)
            self.app_changed.emit("__hub__")
            self.error.emit("ForgeHub update", str(e))

        w.signals.progress.connect(lambda *a: self.app_changed.emit("__hub__"))
        w.signals.finished.connect(done)
        w.signals.failed.connect(fail)
        self.app_changed.emit("__hub__")
        start(w)


__all__ = ["Hub", "AppInUse", "NOT_INSTALLED", "INSTALLED", "UPDATE", "BUSY", "UNAVAILABLE"]
