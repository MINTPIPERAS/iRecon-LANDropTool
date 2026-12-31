from __future__ import annotations

import json
from pathlib import Path

import pytest

pydicom = pytest.importorskip("pydicom")
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

from irecon.dicom_meta import build_info_file


def write_dicom(
    path: Path,
    *,
    patient_id: str = "P001",
    patient_name: str = "TEST^PATIENT",
    birth_date: str = "19800101",
    study_uid: str = "1.2.3.4.5",
    series_uid: str = "1.2.3.4.5.1",
    series_number: str = "1",
    series_description: str = "Scout",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = MRImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    dataset = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    dataset.SOPClassUID = MRImageStorage
    dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    dataset.PatientID = patient_id
    dataset.PatientName = patient_name
    dataset.PatientBirthDate = birth_date
    dataset.PatientSex = "O"
    dataset.PatientAge = "046Y"
    dataset.PatientWeight = "70.0"
    dataset.StudyInstanceUID = study_uid
    dataset.StudyDate = "20261208"
    dataset.StudyTime = "165917.780362"
    dataset.StudyDescription = "NeuSoft/Head/Routine"
    dataset.AccessionNumber = "ACC-1"
    dataset.ReferringPhysicianName = "REF^DOCTOR"
    dataset.InstitutionName = "TEST HOSPITAL"
    dataset.SeriesInstanceUID = series_uid
    dataset.SeriesNumber = series_number
    dataset.Modality = "MR"
    dataset.SeriesDescription = series_description
    dataset.Manufacturer = "NMS"
    dataset.ManufacturerModelName = "NeuMR Universal"
    dataset.MagneticFieldStrength = "3.0"
    dataset.save_as(path, enforce_file_format=True)


def test_builds_patient_study_series_summary(tmp_path: Path) -> None:
    b_root = tmp_path / "b" / "case"
    write_dicom(b_root / "series1" / "00001.dcm", series_uid="1.2.3.4.5.1", series_number="1001")
    write_dicom(b_root / "series1" / "00002.dcm", series_uid="1.2.3.4.5.1", series_number="1001")
    write_dicom(
        b_root / "series2" / "00001.dcm",
        series_uid="1.2.3.4.5.2",
        series_number="4001",
        series_description="MRS",
    )

    output = build_info_file(
        b_root,
        output_dir=tmp_path / "out",
        base_name="case_info.json",
        a_relative="case",
        b_relative="case",
    )

    assert output is not None
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["source"]["dicom_files"] == 3
    assert payload["source"]["read_files"] == 3
    assert payload["source"]["skipped_files"] == 0
    assert payload["source"]["truncated"] is False
    assert payload["source"]["a_relative"] == "case"

    patient = payload["patients"][0]
    assert patient["patient_id"] == "P001"
    assert patient["patient_name"] == "TEST^PATIENT"
    assert patient["birth_date"] == "1980-01-01"
    assert patient["sex"] == "O"
    assert len(patient["studies"]) == 1

    study = patient["studies"][0]
    assert study["study_date"] == "2026-12-08"
    assert study["study_time"] == "16:59:17"
    assert study["study_description"] == "NeuSoft/Head/Routine"
    assert study["study_instance_uid"] == "1.2.3.4.5"
    assert len(study["series"]) == 2
    assert [series["file_count"] for series in study["series"]] == [2, 1]
    assert study["series"][0]["series_number"] == 1001
    assert study["series"][0]["modality"] == "MR"


def test_single_dicom_file_is_supported(tmp_path: Path) -> None:
    file_path = tmp_path / "b" / "image.dcm"
    write_dicom(file_path)

    output = build_info_file(
        file_path,
        output_dir=tmp_path / "out",
        base_name="image_info.json",
        a_relative="image.dcm",
        b_relative="image.dcm",
    )

    assert output is not None
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["source"]["dicom_files"] == 1
    assert payload["patients"][0]["patient_id"] == "P001"


def test_missing_or_unreadable_dicom_returns_none(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert (
        build_info_file(
            empty,
            output_dir=tmp_path / "out",
            base_name="empty_info.json",
            a_relative="empty",
            b_relative="empty",
        )
        is None
    )

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "bad.dcm").write_text("not a dicom file", encoding="utf-8")
    assert (
        build_info_file(
            broken,
            output_dir=tmp_path / "out",
            base_name="broken_info.json",
            a_relative="broken",
            b_relative="broken",
        )
        is None
    )


def test_dicom_without_useful_tags_returns_none(tmp_path: Path) -> None:
    path = tmp_path / "empty_tags.dcm"
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = MRImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    dataset = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    dataset.SOPClassUID = MRImageStorage
    dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    dataset.save_as(path, enforce_file_format=True)

    assert (
        build_info_file(
            path,
            output_dir=tmp_path / "out",
            base_name="empty_tags_info.json",
            a_relative="empty_tags.dcm",
            b_relative="empty_tags.dcm",
        )
        is None
    )
