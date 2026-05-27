from __future__ import annotations

import hashlib
from pathlib import Path


SUPPORTED_EXTENSIONS = {".docx", ".xlsx", ".xls", ".xlsm", ".xlsb"}


def compute_sha256(path: str | Path) -> str:
    file_path = Path(path)
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def detect_document_type(path: str | Path) -> tuple[str, str]:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix == ".docx":
        return "word", "docx"
    if suffix in {".xlsx", ".xlsm"}:
        return "excel", "xlsx"
    if suffix == ".xls":
        return "excel", "xls"
    if suffix == ".xlsb":
        return "excel", "xlsb"
    return "unknown", suffix.lstrip(".")
