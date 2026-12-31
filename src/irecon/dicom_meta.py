"""Extract a compact patient/study/series summary from DICOM headers.

Only file meta and the tags below are read; pixel data is never loaded. This
keeps a large B-side series cheap to summarize and avoids the numpy dependency.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import pydicom

logger = logging.getLogger(__name__)

MAX_DICOM_FILES = 5000

_PATIENT_KEYS = ("patient_id", "patient_name", "birth_date", "sex", "age", "weight")
_STUDY_KEYS = (
    "study_instance_uid",
    "study_date",
    "study_time",
    "study_description",
    "accession_number",
    "referring_physician",
    "institution_name",
)
_SERIES_KEYS = (
    "series_instance_uid",
    "series_number",
    "modality",
    "series_description",
    "manufacturer",
    "manufacturer_model_name",
    "magnetic_field_strength",
)

_SPECIFIC_TAGS = (
    "PatientID",
    "PatientName",
    "PatientBirthDate",
    "PatientSex",
    "PatientAge",
    "PatientWeight",
    "StudyInstanceUID",
    "StudyDate",
    "StudyTime",
    "StudyDescription",
    "AccessionNumber",
    "ReferringPhysicianName",
    "InstitutionName",
    "SeriesInstanceUID",
    "SeriesNumber",
    "Modality",
    "SeriesDescription",
    "Manufacturer",
    "ManufacturerModelName",
    "MagneticFieldStrength",
)


def _text(dataset: Any, keyword: str) -> str:
    value = dataset.get(keyword)
    if value is None:
        return ""
    if type(value).__name__ == "MultiValue":
        return " / ".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _date(value: str) -> str:
    text = value.strip()
    if len(text) >= 8 and text[:8].isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _time(value: str) -> str:
    text = value.strip()
    digits = text.split(".", 1)[0]
    if len(digits) >= 6 and digits[:6].isdigit():
        return f"{digits[:2]}:{digits[2:4]}:{digits[4:6]}"
    return text


def _int_or_text(value: str) -> int | str:
    text = value.strip()
    if text.isdigit():
        return int(text)
    return text


def _iter_dicom_files(path: Path) -> tuple[list[Path], bool]:
    if path.is_file():
        return ([path] if path.suffix.lower() == ".dcm" else []), False
    files: list[Path] = []
    for root, dirs, names in os.walk(path):
        base = Path(root)
        dirs[:] = [name for name in dirs if not (base / name).is_symlink()]
        for name in sorted(names):
            candidate = base / name
            if candidate.is_symlink() or candidate.suffix.lower() != ".dcm":
                continue
            files.append(candidate)
            if len(files) >= MAX_DICOM_FILES:
                return files, True
    files.sort(key=lambda item: str(item).lower())
    return files, False


def _fill(target: dict[str, Any], values: dict[str, Any]) -> None:
    for key, value in values.items():
        if value not in ("", None) and not target.get(key):
            target[key] = value


def _compact(source: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: source[key] for key in keys if source.get(key) not in ("", None)}


def _series_sort_key(item: dict[str, Any]) -> tuple[int, Any]:
    number = item.get("series_number")
    return (0, number) if isinstance(number, int) else (1, str(number or ""))


def _patient_list(patients: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for patient in patients.values():
        studies = list(patient["studies"].values())
        patient_out = _compact(patient, _PATIENT_KEYS)
        patient_out["studies"] = []
        for study in studies:
            series = list(study["series"].values())
            study_out = _compact(study, _STUDY_KEYS)
            study_out["series"] = []
            for item in sorted(series, key=_series_sort_key):
                series_out = _compact(item, _SERIES_KEYS)
                series_out["file_count"] = item.get("file_count", 0)
                study_out["series"].append(series_out)
            patient_out["studies"].append(study_out)
        patient_out["studies"].sort(
            key=lambda item: (
                str(item.get("study_date", "")),
                str(item.get("study_time", "")),
                str(item.get("study_instance_uid", "")),
            )
        )
        result.append(patient_out)
    result.sort(
        key=lambda item: (
            str(item.get("patient_id", "")),
            str(item.get("patient_name", "")),
        )
    )
    return result


def build_info_file(
    b_path: str | Path,
    *,
    output_dir: str | Path,
    base_name: str,
    a_relative: str,
    b_relative: str,
) -> Path | None:
    """Write a JSON summary for one B-side DICOM file/folder.

    Returns ``None`` when there is no DICOM file, no usable metadata, or every
    file is unreadable. The caller treats that as a silent skip.
    """
    files, truncated = _iter_dicom_files(Path(b_path))
    if not files:
        return None

    patients: dict[str, dict[str, Any]] = {}
    read_files = 0
    skipped_files = 0

    for path in files:
        try:
            dataset = pydicom.dcmread(
                path,
                stop_before_pixels=True,
                force=True,
                specific_tags=_SPECIFIC_TAGS,
            )
        except Exception:
            skipped_files += 1
            continue

        patient_id = _text(dataset, "PatientID")
        patient_name = _text(dataset, "PatientName")
        birth_date = _date(_text(dataset, "PatientBirthDate"))
        study_uid = _text(dataset, "StudyInstanceUID")
        study_date = _date(_text(dataset, "StudyDate"))
        study_time = _time(_text(dataset, "StudyTime"))
        study_description = _text(dataset, "StudyDescription")
        series_uid = _text(dataset, "SeriesInstanceUID")
        series_description = _text(dataset, "SeriesDescription")
        if not any(
            (
                patient_id,
                patient_name,
                study_uid,
                study_description,
                series_uid,
                series_description,
            )
        ):
            skipped_files += 1
            continue
        read_files += 1

        patient_key = patient_id or f"{patient_name}|{birth_date}" or "unknown"
        patient = patients.setdefault(
            patient_key,
            {
                "patient_id": patient_id,
                "patient_name": patient_name,
                "birth_date": birth_date,
                "sex": _text(dataset, "PatientSex"),
                "age": _text(dataset, "PatientAge"),
                "weight": _text(dataset, "PatientWeight"),
                "studies": {},
            },
        )
        _fill(
            patient,
            {
                "patient_name": patient_name,
                "birth_date": birth_date,
                "sex": _text(dataset, "PatientSex"),
                "age": _text(dataset, "PatientAge"),
                "weight": _text(dataset, "PatientWeight"),
            },
        )

        study_key = study_uid or f"{study_date}|{study_time}|{study_description}"
        study = patient["studies"].setdefault(
            study_key,
            {
                "study_instance_uid": study_uid,
                "study_date": study_date,
                "study_time": study_time,
                "study_description": study_description,
                "accession_number": _text(dataset, "AccessionNumber"),
                "referring_physician": _text(dataset, "ReferringPhysicianName"),
                "institution_name": _text(dataset, "InstitutionName"),
                "series": {},
            },
        )
        _fill(
            study,
            {
                "study_date": study_date,
                "study_time": study_time,
                "study_description": study_description,
                "accession_number": _text(dataset, "AccessionNumber"),
                "referring_physician": _text(dataset, "ReferringPhysicianName"),
                "institution_name": _text(dataset, "InstitutionName"),
            },
        )

        series_number = _int_or_text(_text(dataset, "SeriesNumber"))
        series_key = series_uid or f"{series_number}|{series_description}"
        series = study["series"].setdefault(
            series_key,
            {
                "series_instance_uid": series_uid,
                "series_number": series_number,
                "modality": _text(dataset, "Modality"),
                "series_description": series_description,
                "manufacturer": _text(dataset, "Manufacturer"),
                "manufacturer_model_name": _text(dataset, "ManufacturerModelName"),
                "magnetic_field_strength": _text(dataset, "MagneticFieldStrength"),
                "file_count": 0,
            },
        )
        _fill(
            series,
            {
                "modality": _text(dataset, "Modality"),
                "series_description": series_description,
                "manufacturer": _text(dataset, "Manufacturer"),
                "manufacturer_model_name": _text(dataset, "ManufacturerModelName"),
                "magnetic_field_strength": _text(dataset, "MagneticFieldStrength"),
            },
        )
        series["file_count"] = int(series.get("file_count", 0)) + 1

    patient_list = _patient_list(patients)
    if not patient_list:
        return None

    payload = {
        "source": {
            "a_relative": Path(a_relative).as_posix(),
            "b_relative": Path(b_relative).as_posix(),
            "dicom_files": len(files),
            "read_files": read_files,
            "skipped_files": skipped_files,
            "truncated": truncated,
        },
        "patients": patient_list,
    }

    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / base_name
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    logger.info("DICOM 信息文件已生成: %s (%s 个文件)", target, read_files)
    return target
