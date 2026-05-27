from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from datacenter_rag.ingestion.models import SourceDocument
from datacenter_rag.utils.files import SUPPORTED_EXTENSIONS, compute_sha256, detect_document_type


def _iter_files(paths: Iterable[str | Path]) -> Iterable[Path]:
    for path in paths:
        candidate = Path(path)
        if candidate.is_dir():
            yield from sorted(item for item in candidate.rglob("*") if item.is_file())
        elif candidate.is_file():
            yield candidate


def _source_category(path: Path) -> str:
    parts = set(path.parts)
    if "知识数据" in parts:
        return "knowledge_base"
    if "工勘单" in parts:
        return "form"
    return "other"


def scan_paths(paths: Iterable[str | Path]) -> list[SourceDocument]:
    documents: list[SourceDocument] = []
    for file_path in _iter_files(paths):
        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        if file_path.name.startswith("~$") or file_path.name.startswith(".~"):
            continue
        doc_type, true_format = detect_document_type(file_path)
        file_hash = compute_sha256(file_path)
        documents.append(
            SourceDocument(
                document_id=file_hash[:12],
                file_name=file_path.name,
                file_path=str(file_path),
                doc_type=doc_type,
                true_format=true_format,
                file_hash=file_hash,
                source_category=_source_category(file_path),
                ingested_at=datetime.now(timezone.utc).isoformat(),
            )
        )
    return documents
