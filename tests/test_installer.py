"""The parts that make the installed copy work: helper processes, settings folder, first start."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import config, main, selftest


def test_helper_processes_start_in_both_copies(monkeypatch: pytest.MonkeyPatch) -> None:
    assert config.module_command("backend.banner_window") == [sys.executable, "-m", "backend.banner_window"]
    monkeypatch.setattr(config, "FROZEN", True)
    assert config.module_command("backend.banner_window") == [sys.executable, "--module", "backend.banner_window"]


def test_data_stays_out_of_the_installed_program(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LIVEGRAVITY_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setattr(config, "IS_MAC", False)
    assert config._data_dir() == tmp_path / "LiveGravity"
    monkeypatch.setattr(config, "IS_MAC", True)
    assert config._data_dir() == Path.home() / "Library" / "Application Support" / "LiveGravity"
    monkeypatch.setenv("LIVEGRAVITY_DATA", str(tmp_path / "other"))
    assert config._data_dir() == tmp_path / "other"


def test_key_is_tried_before_it_is_saved(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Refused(Exception):
        code = 400

    def models(key: str) -> list[str]:
        if key.startswith("wrong"):
            raise Refused
        if key.startswith("offline"):
            raise OSError
        return ["gemini-live-1"]

    monkeypatch.setattr(main, "_list_live_models_sync", models)
    env = tmp_path / ".env"
    client = TestClient(main.create_app(env_path=env))

    def answer(key: str) -> dict[str, object]:
        return client.post("/api/check-key", json={"key": key}).json()

    assert answer("short")["reason"] == "format"
    assert answer("wrong-" + "x" * 30)["reason"] == "refused"
    assert answer("offline-" + "x" * 30)["reason"] == "network"
    assert not env.exists()
    assert answer("  good-" + "x" * 30 + " ")["ok"] is True
    assert "good-" in env.read_text(encoding="utf-8") and client.get("/api/status").json()["has_api_key"] is True


def test_self_test_reports_failures_without_stopping(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> str:
        raise RuntimeError("missing part")

    monkeypatch.setattr(selftest, "CHECKS", {"a": lambda: "fine", "b": broken})
    report = selftest.run()
    assert report["ok"] is False and report["checks"]["a"]["ok"] and "missing part" in report["checks"]["b"]["detail"]
