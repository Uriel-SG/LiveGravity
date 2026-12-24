"""Real update of an installed copy, from one .msi to the next: runs on GitHub's computer before a release is prepared.

    python installer/test_update.py <this version>.msi <next version>.msi

It installs and removes LiveGravity, so it refuses to run on a computer where somebody may be using it.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

APP = "http://127.0.0.1:8765"
PROGRAM = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "LiveGravity" / "LiveGravity.exe"
DATA = Path(os.environ["LOCALAPPDATA"]) / "LiveGravity"


def ask(path: str, method: str = "GET") -> dict[str, Any]:
    return httpx.request(method, APP + path, timeout=20, trust_env=False).json()


def wait(what: str, condition: Any, seconds: float) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = condition()
            if value:
                print(f"ok: {what}")
                return value
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    for log in (DATA / "logs" / "server.log", DATA / "cache" / "updates" / "result.json"):
        print(f"--- {log.name}\n{log.read_text(encoding='utf-8')[-3000:] if log.exists() else 'missing'}")
    raise SystemExit(f"FAILED: {what}")


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("This test replaces and removes the installed LiveGravity: it runs only on GitHub Actions.")
    old, new = (Path(a).resolve() for a in sys.argv[1:3])
    versions = [re.search(r"-(\d+\.\d+\.\d+)-win64", p.name).group(1) for p in (old, new)]  # type: ignore[union-attr]
    print("from", versions[0], "to", versions[1])

    folder = Path(tempfile.mkdtemp())
    (folder / new.name).write_bytes(new.read_bytes())

    def publish(digest: str) -> None:
        asset = {"browser_download_url": f"http://127.0.0.1:8790/{new.name}", "digest": f"sha256:{digest}", "size": new.stat().st_size}
        (folder / "latest.json").write_text(json.dumps({"tag_name": f"v{versions[1]}", "assets": [asset]}), encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", 8790), functools.partial(SimpleHTTPRequestHandler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    subprocess.run(["msiexec", "/i", str(old), "/qn", "/norestart"], check=True)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / ".env").write_text("GEMINI_VOICE=Puck\n", encoding="utf-8")
    subprocess.Popen([str(PROGRAM)], env={**os.environ, "LIVEGRAVITY_TEST_FEED": "http://127.0.0.1:8790/latest.json"})
    wait("the installed copy starts", lambda: ask("/api/status")["version"] == versions[0], 90)

    publish("0" * 64)
    wait("the new version is noticed", lambda: ask("/api/update?force=true")["available"] == versions[1], 20)
    ask("/api/update/install", "POST")
    wait("a file that is not the published one is refused", lambda: ask("/api/update?progress=true").get("reason") == "fingerprint", 60)
    assert ask("/api/status")["version"] == versions[0]

    publish(hashlib.sha256(new.read_bytes()).hexdigest())
    ask("/api/update?force=true")
    began = time.monotonic()
    ask("/api/update/install", "POST")
    wait("the program closes, updates and reopens", lambda: ask("/api/status")["version"] == versions[1], 240)
    print(f"seconds: {time.monotonic() - began:.0f}")
    status = ask("/api/status")
    assert status["voice"] == "Puck", "the settings were lost"
    assert not list((DATA / "cache" / "updates").glob("*.msi*")), "the installer was left behind"
    result = DATA / "cache" / "updates" / "result.json"
    told = ask("/api/update/result") if result.exists() else {"ok": True, "note": "already told by the page"}
    assert told["ok"], told
    print("result:", told)

    subprocess.run(["taskkill", "/f", "/im", "LiveGravity.exe"], check=False)
    subprocess.run(["msiexec", "/x", str(new), "/qn", "/norestart"], check=True)
    assert not PROGRAM.exists() and (DATA / ".env").exists(), "removal must take the program and leave the data"
    print("ALL OK")


if __name__ == "__main__":
    main()
