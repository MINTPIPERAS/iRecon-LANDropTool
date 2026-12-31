from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import irecon.api.app as api
from irecon import workspace
from irecon.api.app import TransferManager, create_app
from irecon.transfer import TransferResult

TOKEN = "b" * 48
HEADERS = {"X-iRecon-Token": TOKEN}


@pytest.fixture(autouse=True)
def lab_edition(monkeypatch):
    """These tests exercise the lab-only import and cleanup endpoints."""
    monkeypatch.setenv("IRECON_EDITION", "lab")


def make_client(manager: TransferManager | None = None) -> TestClient:
    return TestClient(create_app(TOKEN, manager), client=("127.0.0.1", 4567))


def wait_for(client: TestClient, task_id: str, expected: set[str], timeout: float = 3.0) -> dict:
    deadline = time.monotonic() + timeout
    snapshot: dict = {}
    while time.monotonic() < deadline:
        snapshot = client.get(f"/api/transfers/{task_id}", headers=HEADERS).json()
        if snapshot["status"] in expected:
            return snapshot
        time.sleep(0.01)
    raise AssertionError(f"任务未进入 {expected}，最后状态: {snapshot}")


@pytest.fixture()
def workspace_root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "workspace" / "pulseq"
    root.mkdir(parents=True)
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)
    return root


@pytest.fixture()
def usb_root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "usb"
    root.mkdir()
    drive = {
        "path": str(root),
        "letter": "G:",
        "label": "TEST",
        "filesystem": "FAT32",
        "total": 4 * 1024**3,
        "free": 2 * 1024**3,
    }

    def fake_ensure(path: str | None) -> dict:
        if not path:
            raise ValueError("所选 U 盘未连接或不是可移动盘")
        return {**drive, "path": str(root)}

    monkeypatch.setattr(api.usb, "ensure_removable_root", fake_ensure)
    return root


def test_local_scope_endpoint(workspace_root: Path) -> None:
    with make_client() as client:
        response = client.get("/api/local/scope", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["root"] == str(workspace_root)
    assert response.json()["exists"] is True


def test_local_delete_permanently_removes_a_file(workspace_root: Path) -> None:
    target = workspace_root / "old.bin"
    target.write_bytes(b"x")

    with make_client() as client:
        response = client.post(
            "/api/local/delete",
            json={"paths": [str(target)], "permanent": True},
            headers=HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "permanent"
    assert body["removed"] == [str(target)]
    assert body["failed"] == []
    assert not target.exists()


def test_local_delete_outside_workspace_is_reported(
    workspace_root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")

    with make_client() as client:
        response = client.post(
            "/api/local/delete",
            json={"paths": [str(outside)], "permanent": True},
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["removed"] == []
    assert "只能操作指定目录内的文件" in response.json()["failed"][0]["error"]
    assert outside.exists()


def test_local_delete_is_refused_while_a_task_uses_the_file(
    workspace_root: Path, monkeypatch
) -> None:
    source = workspace_root / "active.bin"
    source.write_bytes(b"x")
    release = threading.Event()

    def blocking_upload(**kwargs):
        release.wait(timeout=5)
        return TransferResult(source, "/remote/active.bin", 1, "f" * 64, 0)

    monkeypatch.setattr(api, "upload_file", blocking_upload)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            payload = {
                "host": "192.168.1.23",
                "username": "lin",
                "remote_dir": "/incoming",
                "local_path": str(source),
                "auth_method": "password",
                "password": "secret",
            }
            created = client.post("/api/transfers", json=payload, headers=HEADERS)
            assert created.status_code == 202
            task_id = created.json()["id"]
            wait_for(client, task_id, {"running"})

            response = client.post(
                "/api/local/delete",
                json={"paths": [str(source)], "permanent": True},
                headers=HEADERS,
            )
            assert response.status_code == 400
            assert "正在使用" in response.json()["detail"]
            assert source.exists()
    finally:
        release.set()
        manager.close()


def test_local_delete_is_refused_while_an_import_is_running(
    workspace_root: Path, usb_root: Path, monkeypatch
) -> None:
    source = usb_root / "active.bin"
    source.write_bytes(b"x")
    release = threading.Event()

    def blocking_import(**kwargs):
        release.wait(timeout=5)
        return api.ExportResult(
            Path(kwargs["source_path"]),
            str(workspace_root / "active.bin"),
            1,
            0,
        )

    monkeypatch.setattr(api, "import_file", blocking_import)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            created = client.post(
                "/api/transfers",
                json={
                    "target": "usb_import",
                    "usb_root": str(usb_root),
                    "local_path": str(source),
                },
                headers=HEADERS,
            )
            assert created.status_code == 202
            wait_for(client, created.json()["id"], {"running"})

            target = workspace_root / "other.bin"
            target.write_bytes(b"y")
            response = client.post(
                "/api/local/delete",
                json={"paths": [str(target)], "permanent": True},
                headers=HEADERS,
            )
            assert response.status_code == 400
            assert "导入任务" in response.json()["detail"]
    finally:
        release.set()
        manager.close()


def test_usb_import_task_copies_into_workspace(
    workspace_root: Path, usb_root: Path
) -> None:
    source = usb_root / "payload.bin"
    source.write_bytes(b"imported")

    with make_client() as client:
        created = client.post(
            "/api/transfers",
            json={
                "target": "usb_import",
                "usb_root": str(usb_root),
                "local_path": str(source),
            },
            headers=HEADERS,
        )
        assert created.status_code == 202
        snapshot = wait_for(client, created.json()["id"], {"succeeded"})

    assert snapshot["request"]["target"] == "usb_import"
    assert snapshot["message"] == "导入完成"
    assert (workspace_root / "payload.bin").read_bytes() == b"imported"


def test_usb_import_task_requires_a_drive(tmp_path: Path, workspace_root: Path) -> None:
    source = tmp_path / "payload.bin"
    source.write_bytes(b"x")

    with make_client() as client:
        response = client.post(
            "/api/transfers",
            json={"target": "usb_import", "local_path": str(source)},
            headers=HEADERS,
        )

    assert response.status_code == 422


def test_usb_import_rejects_sources_outside_the_drive(
    workspace_root: Path, usb_root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")

    with make_client() as client:
        response = client.post(
            "/api/transfers",
            json={
                "target": "usb_import",
                "usb_root": str(usb_root),
                "local_path": str(outside),
            },
            headers=HEADERS,
        )

    assert response.status_code == 400
    assert "来源必须是所选 U 盘" in response.json()["detail"]


def test_usb_import_requires_existing_workspace(
    tmp_path: Path, usb_root: Path, monkeypatch
) -> None:
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", tmp_path / "missing")
    source = usb_root / "payload.bin"
    source.write_bytes(b"x")

    with make_client() as client:
        response = client.post(
            "/api/transfers",
            json={
                "target": "usb_import",
                "usb_root": str(usb_root),
                "local_path": str(source),
            },
            headers=HEADERS,
        )

    assert response.status_code == 400
    assert "目标目录不存在" in response.json()["detail"]
