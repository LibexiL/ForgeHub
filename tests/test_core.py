import io
import json
import zipfile
from pathlib import Path

import pytest

from forgehub import manifest
from forgehub.github import Asset, Release
from forgehub.installer import (InstallError, State, carry_over_user_files, install, is_newer, pick_asset,
                                resolve_exe, safe_extract, uninstall)
from forgehub.manifest import AppEntry


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGEHUB_HOME", str(tmp_path / "home"))
    return tmp_path


def A(name, size=10):
    return Asset(name, f"https://example.invalid/{name}", size)


def test_versions():
    assert is_newer("v1.2.0", "v1.1.9")
    assert is_newer("1.10.0", "1.9.0")
    assert not is_newer("v1.0.0", "v1.0.0")
    assert not is_newer("v1.0.0", "v1.0.1")
    assert is_newer("v2.0.0", "v2.0.0-beta1")
    assert is_newer("nightly-b", "nightly-a")  # not comparable: any change is an update


def test_pick_asset_prefers_installer_then_zip():
    assets = [A("App-linux.tar.gz"), A("App.AppImage"), A("App-1.0-android.apk"),
              A("App-Setup-1.0.exe"), A("App-1.0-win-x64.zip"), A("App-1.0-win-arm64.zip"), A("checksums.txt")]
    a, kind = pick_asset(assets)
    assert a.name == "App-Setup-1.0.exe" and kind == "installer"
    a, kind = pick_asset([x for x in assets if "Setup" not in x.name])
    assert a.name == "App-1.0-win-x64.zip" and kind == "zip"


def test_pick_velopack_and_electron_assets():
    velopack = [A("ForgeLauncher-0.1.2-full.nupkg"), A("RELEASES"), A("ForgeLauncher-win-Portable.zip"),
                A("ForgeLauncher-win-Setup.exe"), A("releases.win.json")]
    assert pick_asset(velopack)[0].name == "ForgeLauncher-win-Setup.exe"
    electron = [A("MusicForge-0.2.2-portable.exe"), A("MusicForge-Setup-0.2.2.exe"), A("MusicForge-Setup-0.2.2.exe.blockmap"),
                A("latest.yml"), A("MusicForge-0.2.2-linux-x86_64.AppImage")]
    assert pick_asset(electron, ["MusicForge-Setup-*.exe"])[0].name == "MusicForge-Setup-0.2.2.exe"


def test_pick_asset_installer_and_patterns():
    a, kind = pick_asset([A("Thing-Setup.exe"), A("thing.tar.gz")])
    assert kind == "installer"
    a, kind = pick_asset([A("Thing.exe"), A("Thing-win.zip")], patterns=["*.exe"])
    assert a.name == "Thing.exe" and kind == "exe"
    assert pick_asset([A("thing-linux.zip"), A("x.apk")]) is None


def test_manifest_parses_bundled():
    apps = manifest.parse(manifest.bundled_path().read_text())
    assert {a.id for a in apps} >= {"forgelauncher", "radarforge"}
    with pytest.raises(ValueError):
        manifest.parse(json.dumps({"schema": 1, "apps": [{"id": "Bad Id", "repo": "a/b"}]}))
    with pytest.raises(ValueError):
        manifest.parse(json.dumps({"schema": 99, "apps": []}))


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def test_safe_extract_flattens_and_blocks_traversal(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(make_zip({"App-1.0/App.exe": b"x", "App-1.0/lib/a.dll": b"y"}))
    out = tmp_path / "out"
    safe_extract(z, out)
    assert (out / "App.exe").exists() and (out / "lib" / "a.dll").exists()

    bad = tmp_path / "bad.zip"
    bad.write_bytes(make_zip({"../evil.exe": b"x"}))
    with pytest.raises(InstallError):
        safe_extract(bad, tmp_path / "out2")


def test_resolve_exe_skips_helpers(tmp_path):
    (tmp_path / "unins000.exe").write_bytes(b"x" * 100)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "crashpad_handler.exe").write_bytes(b"x")
    (tmp_path / "bin" / "RadarForge.exe").write_bytes(b"x")
    (tmp_path / "helper.exe").write_bytes(b"x" * 1000)
    app = AppEntry(id="radarforge", name="RadarForge", repo="a/b")
    assert resolve_exe(app, tmp_path).name == "RadarForge.exe"
    app.exe = "helper.exe"
    assert resolve_exe(app, tmp_path).name == "helper.exe"


def test_carry_over(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "data").mkdir(parents=True)
    new.mkdir()
    (old / "settings.json").write_text("mine")
    (old / "data" / "cache.bin").write_text("c")
    (old / "old.dll").write_text("d")
    (new / "defaults.json").write_text("d")
    carry_over_user_files(old, new)
    assert (new / "settings.json").read_text() == "mine"
    assert (new / "data" / "cache.bin").exists()
    assert not (new / "old.dll").exists()


class FakeGH:
    def __init__(self, payload: bytes):
        self.payload = payload

    def download(self, asset, dest, progress=None, cancelled=None):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.payload)
        if progress:
            progress(len(self.payload), len(self.payload))
        return dest


def test_install_update_uninstall_roundtrip():
    app = AppEntry(id="musicforge", name="MusicForge", repo="LibexiL/MusicForge")
    state = State()
    v1 = Release("v1.0.0", "1.0", "", "", False, "", [A("MusicForge-win64.zip")])
    inst = install(app, v1, FakeGH(make_zip({"MusicForge/MusicForge.exe": b"1"})), state)
    assert Path(inst.exe).name == "MusicForge.exe" and inst.tag == "v1.0.0"
    # The app writes a settings file next to itself
    (Path(inst.path) / "config.ini").write_text("volume=3")

    v2 = Release("v1.1.0", "1.1", "", "", False, "", [A("MusicForge-win64.zip")])
    inst2 = install(app, v2, FakeGH(make_zip({"MusicForge.exe": b"2"})), state)
    assert Path(inst2.exe).read_bytes() == b"2"
    assert (Path(inst2.path) / "config.ini").read_text() == "volume=3"
    assert State().get("musicforge").tag == "v1.1.0"

    uninstall(app, state)
    assert not Path(inst2.path).exists()
    assert State().get("musicforge") is None


def test_install_without_windows_asset():
    app = AppEntry(id="x", name="X", repo="a/b")
    rel = Release("v1", "1", "", "", False, "", [A("x.apk")])
    with pytest.raises(InstallError):
        install(app, rel, FakeGH(b""), State())
