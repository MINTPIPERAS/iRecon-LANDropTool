from __future__ import annotations

import posixpath
import time
from pathlib import Path

import pydicom
import pytest
from fastapi.testclient import TestClient
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

import irecon.api.app as api
from irecon.api.app import TransferManager, create_app
from irecon.config import AppConfig
from irecon.transfer import TransferError, TransferResult
from irecon.transfer.tree import TreeFileResult, TreeResult

TOKEN = "c" * 48
HEADERS = {"X-iRecon-Token": TOKEN}


def make_client(manager: TransferManager) -> TestClient:
    return TestClient(create_app(TOKEN, manager), client=("127.0.0.1", 4567))


def wait_for(client: TestClient, task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    snapshot: dict = {}
    while time.monotonic() < deadline:
        snapshot = client.get(f"/api/transfers/{task_id}", headers=HEADERS).json()
        if snapshot["status"] in {"succeeded", "partial", "failed", "cancelled"}:
            return snapshot
        time.sleep(0.02)
    raise AssertionError(f"任务未结束，最后状态: {snapshot}")


def write_dicom(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = MRImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    dataset = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    dataset.SOPClassUID = MRImageStorage
    dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    dataset.PatientID = "P001"
    dataset.PatientName = "TEST^PATIENT"
    dataset.PatientBirthDate = "19800101"
    dataset.PatientSex = "O"
    dataset.StudyInstanceUID = "1.2.3.4.5"
    dataset.StudyDate = "20261208"
    dataset.StudyTime = "165917"
    dataset.StudyDescription = "Routine"
    dataset.SeriesInstanceUID = "1.2.3.4.5.1"
    dataset.SeriesNumber = "1"
    dataset.Modality = "MR"
    dataset.SeriesDescription = "Scout"
    dataset.save_as(path, enforce_file_format=True)


def payload(local_path: Path, *, recursive: bool, remote_name: str | None) -> dict:
    return {
        "target": "sftp",
        "host": "192.168.1.5",
        "port": 22,
        "username": "alice",
        "remote_dir": "/drop",
        "local_path": str(local_path),
        "auth_method": "key",
        "private_key_path": None,
        "recursive": recursive,
        "remote_name": remote_name,
    }


@pytest.fixture()
def roots(tmp_path: Path, monkeypatch):
    a_root = tmp_path / "a"
    b_root = tmp_path / "b"
    a_root.mkdir()
    b_root.mkdir()
    monkeypatch.setattr(
        api,
        "load_config",
        lambda: AppConfig(
            companion_a_root=str(a_root),
            companion_b_root=str(b_root),
            transfer_root=str(tmp_path),
        ),
    )
    monkeypatch.setattr(api.hostkeys, "known_hosts_path", lambda: tmp_path / "known_hosts")
    return a_root, b_root


def fake_uploads(monkeypatch, calls: list[tuple], *, fail_info: bool = False) -> None:
    def fake_tree(**kwargs):
        local = Path(kwargs["local_path"])
        remote_root = posixpath.join(kwargs["remote_dir"], kwargs["remote_name"])
        calls.append(("tree", str(local), kwargs["remote_name"], remote_root))
        progress = kwargs.get("progress")
        if progress:
            progress(1, 1)
        return TreeResult(
            local_root=local,
            remote_root=remote_root,
            files=(TreeFileResult("a.raw", f"{remote_root}/a.raw", 1, True),),
            ok_count=1,
            failed_count=0,
            skipped=(),
            size=1,
        )

    def fake_file(**kwargs):
        local = Path(kwargs["local_path"])
        remote_name = kwargs.get("remote_name")
        remote_path = posixpath.join(
            kwargs["remote_dir"], remote_name or local.name
        )
        calls.append(("file", str(local), remote_name, kwargs["remote_dir"]))
        if fail_info and remote_name and remote_name.endswith("_info.json"):
            raise TransferError("信息文件上传失败", code="transfer_failed")
        progress = kwargs.get("progress")
        if progress:
            progress(1, 1)
        return TransferResult(local, remote_path, 1, "sha", 0)

    monkeypatch.setattr(api, "upload_tree", fake_tree)
    monkeypatch.setattr(api, "upload_file", fake_file)


def test_folder_transfer_attaches_info_inside_a(tmp_path, roots, monkeypatch) -> None:
    a_root, b_root = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "a.raw").write_bytes(b"a")
    write_dicom(b_root / "case" / "00001.dcm")

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            response = client.post(
                "/api/transfers",
                headers=HEADERS,
                json=payload(a_root / "case", recursive=True, remote_name="case"),
            )
            assert response.status_code == 202
            task = response.json()
            final = wait_for(client, task["id"])

        assert final["status"] == "succeeded"
        assert final["companion"] == {
            "kind": "dicom_info",
            "remote_name": "case_info.json",
        }
        assert final["result"]["companion"]["remote_path"] == "/drop/case/case_info.json"
        assert calls[0][0] == "tree"
        assert calls[0][2] == "case"
        assert calls[1][0] == "file"
        assert calls[1][2] == "case_info.json"
        assert calls[1][3] == "/drop/case"
    finally:
        manager.close()


def test_file_transfer_attaches_info_as_sibling(tmp_path, roots, monkeypatch) -> None:
    a_root, b_root = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "img.dcm").write_bytes(b"a")
    write_dicom(b_root / "case" / "img.dcm")

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            response = client.post(
                "/api/transfers",
                headers=HEADERS,
                json=payload(a_root / "case" / "img.dcm", recursive=False, remote_name=None),
            )
            assert response.status_code == 202
            final = wait_for(client, response.json()["id"])

        assert final["status"] == "succeeded"
        assert final["result"]["companion"]["remote_path"] == "/drop/img_info.json"
        assert calls[0][0] == "file"
        assert calls[0][2] is None
        assert calls[1][0] == "file"
        assert calls[1][2] == "img_info.json"
        assert calls[1][3] == "/drop"
    finally:
        manager.close()


def test_missing_b_is_silent(tmp_path, roots, monkeypatch) -> None:
    a_root, _ = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "a.raw").write_bytes(b"a")

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            response = client.post(
                "/api/transfers",
                headers=HEADERS,
                json=payload(a_root / "case", recursive=True, remote_name="case"),
            )
            final = wait_for(client, response.json()["id"])

        assert final["status"] == "succeeded"
        assert final["companion"] is None
        assert "companion" not in final["result"]
        assert [call[0] for call in calls] == ["tree"]
    finally:
        manager.close()


def test_empty_b_folder_is_silent(tmp_path, roots, monkeypatch) -> None:
    a_root, b_root = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "a.raw").write_bytes(b"a")
    (b_root / "case").mkdir()

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            response = client.post(
                "/api/transfers",
                headers=HEADERS,
                json=payload(a_root / "case", recursive=True, remote_name="case"),
            )
            final = wait_for(client, response.json()["id"])

        assert final["status"] == "succeeded"
        assert final["companion"] is None
        assert [call[0] for call in calls] == ["tree"]
    finally:
        manager.close()


def test_info_upload_failure_marks_partial(tmp_path, roots, monkeypatch) -> None:
    a_root, b_root = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "a.raw").write_bytes(b"a")
    write_dicom(b_root / "case" / "00001.dcm")

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls, fail_info=True)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            response = client.post(
                "/api/transfers",
                headers=HEADERS,
                json=payload(a_root / "case", recursive=True, remote_name="case"),
            )
            final = wait_for(client, response.json()["id"])

        assert final["status"] == "partial"
        assert final["error_code"] == "companion_failed"
        assert final["result"]["companion"]["error"] == "信息文件上传失败"
        assert calls[0][0] == "tree"
        assert calls[1][0] == "file"
    finally:
        manager.close()


def test_scheduled_transfer_does_not_attach_companion(tmp_path, roots, monkeypatch) -> None:
    a_root, b_root = roots
    (a_root / "case").mkdir()
    (a_root / "case" / "a.raw").write_bytes(b"a")
    write_dicom(b_root / "case" / "00001.dcm")

    calls: list[tuple] = []
    fake_uploads(monkeypatch, calls)
    manager = TransferManager(max_workers=1)
    try:
        with make_client(manager) as client:
            task = manager.start(
                api.TransferRequest(**payload(a_root / "case", recursive=True, remote_name="case")),
                source="schedule",
            )
            final = wait_for(client, task.task_id)

        assert final["status"] == "succeeded"
        assert final["companion"] is None
        assert [call[0] for call in calls] == ["tree"]
    finally:
        manager.close()
