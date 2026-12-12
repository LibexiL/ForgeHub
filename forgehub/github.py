"""Small GitHub client: releases with ETag caching, plus streaming downloads.

Unauthenticated GitHub API calls are limited to 60 an hour. Every request here
is conditional (If-None-Match), and a 304 answer does not count against that
limit, so routine checks are nearly free.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests

from . import __version__
from .config import cache_dir, read_json, write_json

API = "https://api.github.com"


class GitHubError(Exception):
    pass


class RateLimited(GitHubError):
    def __init__(self, reset_at: float):
        self.reset_at = reset_at
        mins = max(1, int((reset_at - time.time()) / 60) + 1)
        super().__init__(f"GitHub rate limit reached, resets in about {mins} min. "
                         "Add a GitHub token in Settings to raise the limit.")


@dataclass
class Asset:
    name: str
    url: str
    size: int
    digest: str = ""  # "sha256:<hex>" when GitHub provides it

    @classmethod
    def from_api(cls, a: dict) -> "Asset":
        return cls(a["name"], a["browser_download_url"], int(a.get("size") or 0), a.get("digest") or "")


@dataclass
class Release:
    tag: str
    name: str
    body: str
    published_at: str
    prerelease: bool
    html_url: str
    assets: list[Asset] = field(default_factory=list)

    @classmethod
    def from_api(cls, r: dict) -> "Release":
        return cls(
            tag=r.get("tag_name") or "",
            name=r.get("name") or r.get("tag_name") or "",
            body=r.get("body") or "",
            published_at=r.get("published_at") or "",
            prerelease=bool(r.get("prerelease")),
            html_url=r.get("html_url") or "",
            assets=[Asset.from_api(a) for a in r.get("assets", [])],
        )


class GitHub:
    def __init__(self, token: str = ""):
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"ForgeHub/{__version__}",
        })
        self.set_token(token)
        self._cache_path = cache_dir() / "http_cache.json"
        self._cache: dict = read_json(self._cache_path, {})
        self._lock = threading.Lock()

    def set_token(self, token: str) -> None:
        token = (token or "").strip()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        else:
            self.session.headers.pop("Authorization", None)

    # -- cached GET ---------------------------------------------------------
    def get_json(self, url: str, timeout: float = 15):
        with self._lock:
            cached = self._cache.get(url)
        headers = {}
        if cached and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        try:
            resp = self.session.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as e:
            if cached:
                return cached["data"]
            raise GitHubError(f"Network error: {e}") from e

        if resp.status_code == 304 and cached:
            return cached["data"]
        if resp.status_code in (403, 429) and resp.headers.get("X-RateLimit-Remaining") == "0":
            if cached:
                return cached["data"]
            raise RateLimited(float(resp.headers.get("X-RateLimit-Reset", time.time() + 3600)))
        if resp.status_code == 404:
            raise GitHubError(f"Not found: {url}")
        if not resp.ok:
            if cached:
                return cached["data"]
            raise GitHubError(f"GitHub answered {resp.status_code} for {url}")

        data = resp.json()
        etag = resp.headers.get("ETag")
        if etag:
            with self._lock:
                self._cache[url] = {"etag": etag, "data": data}
                write_json(self._cache_path, self._cache)
        return data

    def releases(self, repo: str, include_prereleases: bool = False, limit: int = 10) -> list[Release]:
        data = self.get_json(f"{API}/repos/{repo}/releases?per_page={limit}")
        out = [Release.from_api(r) for r in data if not r.get("draft")]
        if not include_prereleases:
            out = [r for r in out if not r.prerelease]
        return out

    # -- downloads ----------------------------------------------------------
    def download(self, asset: Asset, dest: Path,
                 progress: Callable[[int, int], None] | None = None,
                 cancelled: Callable[[], bool] | None = None) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        sha = hashlib.sha256()
        done = 0
        # Asset downloads go to a CDN that rejects the API's Authorization header on redirect,
        # so use a plain request here.
        with requests.get(asset.url, stream=True, timeout=30,
                          headers={"User-Agent": f"ForgeHub/{__version__}"}) as resp:
            if not resp.ok:
                raise GitHubError(f"Download failed ({resp.status_code}) for {asset.name}")
            total = int(resp.headers.get("Content-Length") or asset.size or 0)
            with open(part, "wb") as f:
                for chunk in resp.iter_content(chunk_size=256 * 1024):
                    if cancelled and cancelled():
                        f.close()
                        part.unlink(missing_ok=True)
                        raise GitHubError("Download cancelled")
                    f.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)

        if asset.size and done != asset.size:
            part.unlink(missing_ok=True)
            raise GitHubError(f"{asset.name} downloaded incompletely ({done} of {asset.size} bytes)")
        if asset.digest.startswith("sha256:") and sha.hexdigest() != asset.digest.split(":", 1)[1].lower():
            part.unlink(missing_ok=True)
            raise GitHubError(f"{asset.name} failed its checksum check, so it was not installed")
        part.replace(dest)
        return dest

    def fetch_text(self, url: str, timeout: float = 15) -> str:
        resp = self.session.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp.text
