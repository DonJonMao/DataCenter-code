from __future__ import annotations

from pydantic import BaseModel


class SourceDocument(BaseModel):
    document_id: str
    file_name: str
    file_path: str
    doc_type: str
    true_format: str
    file_hash: str
    source_category: str
    ingested_at: str
