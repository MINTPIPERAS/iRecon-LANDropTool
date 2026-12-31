from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient

from irecon import edition
from irecon.api.app import TransferManager, create_app

TOKEN = "e" * 48
HEADERS = {"X-iRecon-Token": TOKEN}


@pytest.fixture(autouse=True)
def standard_edition(monkeypatch):
    # Tests must not depend on the branch default (standard on main, lab on
    # 实验室特供ver); pin the edition for every test.
    monkeypatch.setenv("IRECON_EDITION", "standard")


def make_client() -> TestClient:
    return TestClient(create_app(TOKEN, TransferManager()), client=("127.0.0.1", 4567))


def test_standard_edition_hides_lab_routes() -> None:
    client = make_client()

    health = client.get("/health", headers=HEADERS)
    assert health.status_code == 200
    assert health.json() == {"status": "ready", "edition": "standard"}
    assert client.get("/api/local/scope", headers=HEADERS).status_code == 404
    assert (
        client.post(
            "/api/local/delete", headers=HEADERS, json={"paths": ["D:/case/a.bin"]}
        ).status_code
        == 404
    )


def test_standard_edition_rejects_usb_import() -> None:
    client = make_client()

    response = client.post(
        "/api/transfers",
        headers=HEADERS,
        json={"target": "usb_import", "usb_root": "G:/", "local_path": "G:/a.bin"},
    )

    assert response.status_code == 400
    assert "不提供" in response.json()["detail"]


def test_lab_edition_exposes_lab_routes(monkeypatch) -> None:
    monkeypatch.setenv("IRECON_EDITION", "lab")
    client = make_client()

    assert client.get("/health", headers=HEADERS).json()["edition"] == "lab"
    scope = client.get("/api/local/scope", headers=HEADERS)
    assert scope.status_code == 200
    assert "root" in scope.json()


def _freeze(monkeypatch, tmp_path, marker: str | None) -> None:
    executable = tmp_path / "irecon-service.exe"
    executable.write_bytes(b"")
    if marker is not None:
        (tmp_path / "edition.txt").write_text(marker, encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))


def test_frozen_marker_overrides_environment(monkeypatch, tmp_path) -> None:
    _freeze(monkeypatch, tmp_path, "lab\n")
    monkeypatch.setenv("IRECON_EDITION", "standard")

    assert edition.current_edition() == "lab"
    assert edition.is_lab() is True


def test_frozen_marker_missing_fails_closed(monkeypatch, tmp_path) -> None:
    _freeze(monkeypatch, tmp_path, None)
    monkeypatch.setenv("IRECON_EDITION", "lab")

    assert edition.current_edition() == "standard"
    assert edition.is_lab() is False
