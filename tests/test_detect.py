import os
import stat
from pathlib import Path

import pytest

from forgehub import detect
from forgehub.github import Asset, Release
from forgehub.installer import State, install, quiet_uninstall_command
from forgehub.manifest import AppEntry


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGEHUB_HOME", str(tmp_path / "home"))


def app(name, **kw):
    return AppEntry(id=name.lower(), name=name, repo=f"LibexiL/{name}", **kw)


def entry(display, folder="", version="", icon="", uninstall=""):
    return {"key": "k", "scope": "user", "DisplayName": display, "DisplayVersion": version, "InstallLocation": folder,
            "DisplayIcon": icon, "UninstallString": uninstall, "QuietUninstallString": "", "Publisher": ""}


@pytest.mark.parametrize("display,ok", [
    ("RadarForge", True),
    ("RadarForge version 1.32.0", True),    # Inno Setup default
    ("RadarForge 1.32.0", True),            # electron-builder style
    ("RadarForge v1.32.0 (x64)", True),
    ("radarforge", True),
    ("RadarForge Android Tools", False),
    ("NotRadarForge", False),
])
def test_matches(display, ok):
    assert detect.matches(app("RadarForge"), entry(display)) is ok


def test_registry_name_override():
    a = app("ForgeLauncher", registry="Forge Launcher")
    assert detect.matches(a, entry("Forge Launcher"))
    assert not detect.matches(a, entry("ForgeLauncher"))


def test_scan_inno_electron_velopack(tmp_path):
    inno = tmp_path / "Programs" / "RadarForge"
    inno.mkdir(parents=True)
    (inno / "RadarForge.exe").write_bytes(b"x")
    (inno / "unins000.exe").write_bytes(b"x")

    electron = tmp_path / "Programs" / "musicforge"
    electron.mkdir(parents=True)
    (electron / "MusicForge.exe").write_bytes(b"x")

    velo = tmp_path / "ForgeLauncher"
    (velo / "current").mkdir(parents=True)
    (velo / "current" / "ForgeLauncher.exe").write_bytes(b"x")
    (velo / "Update.exe").write_bytes(b"x")

    entries = [
        entry("RadarForge version 1.32.0", str(inno), "1.32.0", str(inno / "RadarForge.exe"), f'"{inno / "unins000.exe"}"'),
        entry("MusicForge 0.2.2", "", "0.2.2", f"{electron / 'MusicForge.exe'},0",
              f'"{electron / "Uninstall MusicForge.exe"}" /currentuser'),
        entry("ForgeLauncher", str(velo), "0.1.2", str(velo / "app.ico"), f'"{velo / "Update.exe"}" --uninstall'),
        entry("Something Else", str(tmp_path), "9.9"),
    ]
    found = detect.scan([app("RadarForge"), app("MusicForge"), app("ForgeLauncher"), app("QuakeForge")], entries)
    assert set(found) == {"radarforge", "musicforge", "forgelauncher"}
    assert found["radarforge"].tag == "v1.32.0" and Path(found["radarforge"].exe).name == "RadarForge.exe"
    assert found["musicforge"].path == str(electron) and found["musicforge"].tag == "v0.2.2"
    assert Path(found["forgelauncher"].exe).name == "ForgeLauncher.exe"
    assert all(f.kind == "system" for f in found.values())


def test_missing_folder_is_ignored(tmp_path):
    assert detect.scan([app("RadarForge")], [entry("RadarForge", str(tmp_path / "gone"), "1.0")]) == {}


def test_split_and_quiet_uninstall():
    assert detect.split_command('"C:\\A B\\unins000.exe"') == ("C:\\A B\\unins000.exe", "")
    assert detect.split_command("C:\\X\\Uninstall X.exe /currentuser") == ("C:\\X\\Uninstall X.exe", "/currentuser")
    assert quiet_uninstall_command('"C:\\A\\unins000.exe"').endswith("/VERYSILENT /SUPPRESSMSGBOXES /NORESTART")
    assert quiet_uninstall_command('"C:\\A\\Uninstall MusicForge.exe" /currentuser') == '"C:\\A\\Uninstall MusicForge.exe" /currentuser /S'
    assert quiet_uninstall_command("MsiExec.exe /I{ABC}") == '"MsiExec.exe" /X{ABC} /passive'
    assert quiet_uninstall_command('"C:\\F\\Update.exe" --uninstall') == '"C:\\F\\Update.exe" --uninstall'


def test_version_from_path():
    assert detect.version_from_path(Path("C:/Users/b/Downloads/RadarForge-v1.32.0-win64/RadarForge.exe")) == "v1.32.0"
    assert detect.version_from_path(Path("C:/Apps/Thing/Thing.exe")) == ""


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script as a stand-in installer")
def test_installer_install_records_system_install(tmp_path, monkeypatch):
    installed_dir = tmp_path / "Programs" / "RadarForge"

    class FakeGH:
        def download(self, asset, dest, progress=None, cancelled=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(f"#!/bin/sh\nmkdir -p '{installed_dir}' && touch '{installed_dir}/RadarForge.exe'\n")
            dest.chmod(dest.stat().st_mode | stat.S_IEXEC)
            return dest

    def fake_registry():
        if installed_dir.exists():
            return [entry("RadarForge version 2.0.0", str(installed_dir), "2.0.0")]
        return []
    monkeypatch.setattr(detect, "registry_entries", fake_registry)

    a = app("RadarForge", asset=["RadarForge-Setup-*.exe"])
    rel = Release("v2.0.0", "", "", "", False, "", [Asset("RadarForge-Setup-2.0.0.exe", "u", 0)])
    state = State()
    inst = install(a, rel, FakeGH(), state)
    assert inst.kind == "system" and inst.tag == "v2.0.0"
    assert State().apps == {}  # the registry is the record, not installed.json
