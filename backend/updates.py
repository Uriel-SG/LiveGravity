"""Tells the user when a new version is published and, if they press the button, installs it and reopens the program.

Nothing is downloaded or installed without that press. The file comes only from this project's releases on GitHub and is
used only if its SHA-256 is the one GitHub declares for it.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from backend import __version__
from backend.config import DATA_DIR, FROZEN

RELEASES = "https://github.com/Uriel-SG/LiveGravity/releases"
FEED = "https://api.github.com/repos/Uriel-SG/LiveGravity/releases/latest"  # drafts and pre-releases are never in it
FOLDER = DATA_DIR / "cache" / "updates"
FRESH_SECONDS = 3 * 3600
MAX_BYTES = 400_000_000

def _package() -> str:
    """End of the name of the file made for this computer."""
    if sys.platform != "darwin":
        return "-win64.msi"
    return "-macos-arm64.dmg" if platform.machine() == "arm64" else "-macos-intel.dmg"


PACKAGE = _package()
BY_ITSELF = sys.platform == "win32"  # elsewhere the bar opens the download page
quit_now = threading.Event()  # set when the program must close to let the installer replace its files

_lock = threading.Lock()
_state: dict[str, Any] = {"phase": "idle", "percent": 0}
_found: dict[str, Any] = {}
_checked_at = 0.0


class UpdateError(Exception):
    pass


def _feed() -> tuple[str, str]:
    """Address asked for the latest release and the only one its installer may come from. A test may use this computer instead."""
    test = os.environ.get("LIVEGRAVITY_TEST_FEED", "").strip()
    if test and urlsplit(test).hostname == "127.0.0.1":
        return test, test.rsplit("/", 1)[0] + "/"
    return FEED, f"{RELEASES}/download/"


def numbers(version: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(version).strip())
    return tuple(int(n) for n in match.groups()) if match else ()


def read_release(release: dict[str, Any], origin: str) -> dict[str, Any]:
    """What is needed of GitHub's answer; {} when it is not newer or has no installer that can be verified."""
    version = numbers(release.get("tag_name", ""))
    if not version or version <= numbers(__version__):
        return {}
    for asset in release.get("assets") or []:
        address, digest = str(asset.get("browser_download_url", "")), str(asset.get("digest") or "")
        if address.startswith(origin) and address.endswith(PACKAGE) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            return {"version": ".".join(map(str, version)), "url": address, "sha256": digest[7:], "size": int(asset.get("size") or 0)}
    return {}


def check(force: bool = False) -> dict[str, Any]:
    global _checked_at, _found
    if force or not _checked_at or time.monotonic() - _checked_at > FRESH_SECONDS:
        feed, origin = _feed()
        try:
            reply = httpx.get(feed, timeout=10, headers={"Accept": "application/vnd.github+json", "User-Agent": "desktop-app"})
            reply.raise_for_status()
            _found = read_release(reply.json(), origin)
            _checked_at = time.monotonic()
        except (httpx.HTTPError, ValueError) as exc:
            return {**status(), "reachable": False, "detail": type(exc).__name__}
    return {**status(), "reachable": True}


def status() -> dict[str, Any]:
    return {
        "current": __version__,
        "available": _found.get("version", ""),
        "page": f"{RELEASES}/latest",
        "automatic": FROZEN and BY_ITSELF,  # a copy of the source is updated with git
        "installed": FROZEN,
        **_state,
    }


def _download(found: dict[str, Any]) -> Path:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for old in FOLDER.glob("*.msi*"):
        old.unlink(missing_ok=True)
    part, done = FOLDER / f"LiveGravity-{found['version']}.msi.part", 0
    digest = hashlib.sha256()
    with httpx.stream("GET", found["url"], timeout=30, follow_redirects=True, headers={"User-Agent": "desktop-app"}) as reply:
        reply.raise_for_status()
        with part.open("wb") as file:
            for chunk in reply.iter_bytes(262_144):
                done += len(chunk)
                if done > MAX_BYTES:
                    raise UpdateError("size")
                digest.update(chunk)
                file.write(chunk)
                if found["size"]:
                    _state["percent"] = min(100, done * 100 // found["size"])
    if digest.hexdigest() != found["sha256"]:
        part.unlink(missing_ok=True)
        raise UpdateError("fingerprint")
    return part.replace(part.with_suffix(""))


# Runs outside the program, which cannot replace its own files. Paths arrive as environment variables, never as code.
_HELPER = r"""
$exe = $env:LG_EXE
try { Wait-Process -Id ([int]$env:LG_PID) -Timeout 25 -ErrorAction Stop } catch {}
$until = (Get-Date).AddSeconds(8)
do {
  $left = @(Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($exe)) -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe })
  if ($left.Count) { Start-Sleep -Milliseconds 300 }
} while ($left.Count -and (Get-Date) -lt $until)
$left | Stop-Process -Force -ErrorAction SilentlyContinue
$run = Start-Process msiexec.exe -ArgumentList @('/i', ('"' + $env:LG_MSI + '"'), '/passive', '/norestart') -Wait -PassThru
[IO.File]::WriteAllText($env:LG_RESULT, '{"code": ' + $run.ExitCode + ', "version": "' + $env:LG_VERSION + '"}')
Remove-Item -LiteralPath $env:LG_MSI -Force -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe }
"""


def _launch_installer(msi: Path, version: str) -> None:
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "TCL_", "TK_"))}
    environment.update(
        LG_EXE=sys.executable, LG_PID=str(os.getpid()), LG_MSI=str(msi), LG_VERSION=version, LG_RESULT=str(FOLDER / "result.json")
    )
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    subprocess.Popen(
        [str(powershell), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _HELPER],
        env=environment,
        cwd=str(FOLDER),  # not the program folder, which would stay in use
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=0x08000000 | 0x00000200,  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    )


def _update(found: dict[str, Any]) -> None:
    try:
        msi = _download(found)
        _state.update(phase="installing", percent=100)
        _launch_installer(msi, found["version"])
    except UpdateError as exc:
        _state.update(phase="error", reason=str(exc))
    except Exception as exc:  # network, disk, antivirus: the program stays as it is
        print(f"Update failed: {type(exc).__name__}: {exc}")
        _state.update(phase="error", reason="download" if isinstance(exc, httpx.HTTPError) else "other")
    else:
        time.sleep(1.5)  # the page shows what is about to happen
        quit_now.set()


def install() -> dict[str, Any]:
    with _lock:
        if not status()["automatic"] or not _found or _state["phase"] in {"downloading", "installing"}:
            return status()
        _state.clear()
        _state.update(phase="downloading", percent=0)
        threading.Thread(target=_update, args=(dict(_found),), daemon=True, name="update").start()
    return status()


def last_result() -> dict[str, Any]:
    """How the last update went, told once at the following start."""
    path = FOLDER / "result.json"
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
    except (OSError, ValueError):
        return {}
    return {"ok": result.get("code") in (0, 3010) and result.get("version") == __version__, "version": str(result.get("version", ""))}
