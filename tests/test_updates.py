"""New versions: noticed only when newer and verifiable, installed only if the file is the published one."""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main, updates

ORIGIN = f"{updates.RELEASES}/download/"
GOOD = b"installer" * 1000


def _release(tag: str = "v99.0.0", address: str = ORIGIN + "v99.0.0/LiveGravity-99.0.0-win64.msi", digest: str = "") -> dict[str, Any]:
    digest = digest or "sha256:" + hashlib.sha256(GOOD).hexdigest()
    return {"tag_name": tag, "assets": [{"browser_download_url": address, "digest": digest, "size": len(GOOD)}]}


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LIVEGRAVITY_TEST_FEED", raising=False)
    monkeypatch.setattr(updates, "FOLDER", tmp_path / "updates")
    monkeypatch.setattr(updates, "_state", {"phase": "idle", "percent": 0})
    monkeypatch.setattr(updates, "_found", {})
    monkeypatch.setattr(updates, "_checked_at", 0.0)
    monkeypatch.setattr(updates, "FROZEN", True)
    monkeypatch.setattr(updates, "PACKAGE", "-win64.msi")
    monkeypatch.setattr(updates, "BY_ITSELF", True)
    updates.quit_now.clear()


@pytest.mark.parametrize(
    "release",
    [
        _release(tag=f"v{updates.__version__}"),
        _release(tag="v0.0.1"),
        _release(tag="nightly"),
        _release(digest="md5:00"),
        _release(address="https://github.com/someone-else/LiveGravity/releases/download/v99.0.0/LiveGravity-99.0.0-win64.msi"),
        _release(address=ORIGIN + "v99.0.0/other.exe"),
        {"tag_name": "v99.0.0"},
    ],
)
def test_nothing_is_offered_unless_newer_and_verifiable(release: dict[str, Any]) -> None:
    assert updates.read_release(release, ORIGIN) == {}


def test_versions_are_compared_as_numbers() -> None:
    assert updates.numbers("v4.10.0") > updates.numbers("4.9.12")
    assert updates.read_release(_release(), ORIGIN)["version"] == "99.0.0"


def test_only_this_computer_can_stand_in_for_github(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEGRAVITY_TEST_FEED", "https://evil.example/latest.json")
    assert updates._feed() == (updates.FEED, ORIGIN)
    monkeypatch.setenv("LIVEGRAVITY_TEST_FEED", "http://127.0.0.1.evil.example/latest.json")
    assert updates._feed()[0] == updates.FEED


def _serve(monkeypatch: pytest.MonkeyPatch, content: bytes) -> list[str]:
    launched: list[str] = []

    @contextlib.contextmanager
    def stream(_method: str, url: str, **_options: Any) -> Iterator[httpx.Response]:
        yield httpx.Response(200, content=content, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(updates, "_launch_installer", lambda msi, version: launched.append(f"{msi.name} {msi.read_bytes() == content}"))
    monkeypatch.setattr(updates.time, "sleep", lambda _s: None)
    return launched


def test_the_published_file_is_installed_and_the_program_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    launched = _serve(monkeypatch, GOOD)
    updates._update(updates.read_release(_release(), ORIGIN))
    assert launched == ["LiveGravity-99.0.0.msi True"] and updates.quit_now.is_set()


def test_a_different_file_is_thrown_away_and_the_program_stays_open(monkeypatch: pytest.MonkeyPatch) -> None:
    launched = _serve(monkeypatch, b"something else")
    updates._update(updates.read_release(_release(), ORIGIN))
    assert launched == [] and not updates.quit_now.is_set() and not list(updates.FOLDER.iterdir())
    assert updates.status()["phase"] == "error" and updates.status()["reason"] == "fingerprint"


def test_a_copy_of_the_source_is_never_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "FROZEN", False)
    monkeypatch.setattr(updates, "_found", updates.read_release(_release(), ORIGIN))
    assert updates.install()["phase"] == "idle" and updates.status()["automatic"] is False


def test_the_page_can_ask_and_the_check_can_be_switched_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked: list[str] = []

    def get(url: str, **_options: Any) -> httpx.Response:
        asked.append(url)
        return httpx.Response(200, json=_release(), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    env = tmp_path / ".env"
    client = TestClient(main.create_app(env_path=env))
    env.write_text("UPDATE_CHECK=off\n", encoding="utf-8")
    assert client.get("/api/update").json()["available"] == "" and asked == []
    env.write_text("", encoding="utf-8")
    assert client.get("/api/update").json()["available"] == "99.0.0"
    client.get("/api/update")
    assert asked == [updates.FEED]  # not asked again so soon


def test_no_connection_is_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(*_a: Any, **_k: Any) -> httpx.Response:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", get)
    assert updates.check()["reachable"] is False


def test_the_outcome_is_told_once() -> None:
    updates.FOLDER.mkdir()
    (updates.FOLDER / "result.json").write_text(f'{{"code": 0, "version": "{updates.__version__}"}}', encoding="utf-8")
    assert updates.last_result() == {"ok": True, "version": updates.__version__}
    assert updates.last_result() == {}
    (updates.FOLDER / "result.json").write_text('{"code": 1602, "version": "99.0.0"}', encoding="utf-8")
    assert updates.last_result()["ok"] is False
