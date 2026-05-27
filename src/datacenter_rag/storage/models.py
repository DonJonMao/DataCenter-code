from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SourceDocumentRecord(SQLModel, table=True):
    id: str = Field(primary_key=True)
    file_name: str
    file_path: str = Field(index=True)
    doc_type: str
    true_format: str
    file_hash: str = Field(index=True)
    source_category: str
    ingested_at: str = Field(default_factory=now_iso)


class EntityRecord(SQLModel, table=True):
    entity_id: str = Field(primary_key=True)
    entity_type: str = Field(index=True)
    canonical_name: str = Field(index=True)
    aliases_json: str = "[]"
    parent_entity_id: str | None = Field(default=None, index=True)
    status: str = "high-confidence"
    source_documents_json: str = "[]"
    notes: str | None = None


class SlotPolicyRecord(SQLModel, table=True):
    slot_code: str = Field(primary_key=True)
    display_name: str = Field(index=True)
    aliases_json: str = "[]"
    value_type: str
    default_scope_level: str
    allow_inheritance: bool = False
    auto_fill_strategy: str = "manual_only"
    risk_level: str = "medium"


class GlossaryTermRecord(SQLModel, table=True):
    term: str = Field(primary_key=True)
    normalized_term: str = Field(index=True)
    term_type: str
    definition: str
    aliases_json: str = "[]"
    related_slot_codes_json: str = "[]"
    status: str = "high-confidence"


class CanonicalFactRecord(SQLModel, table=True):
    fact_id: str = Field(primary_key=True)
    document_id: str | None = Field(default=None, index=True)
    slot_code: str = Field(index=True)
    entity_id: str | None = Field(default=None, index=True)
    scope_level: str
    scope_status: str
    scope_confidence: float
    candidate_entity_ids_json: str = "[]"
    scope_reason: str | None = None
    value_type: str
    value_json: str
    unit: str | None = None
    normalized_value_json: str | None = None
    raw_value: str
    confidence: float = 0.8
    evidence_ids_json: str = "[]"
    extraction_method: str = "rule"
    created_at: str = Field(default_factory=now_iso)


class FillRunRecord(SQLModel, table=True):
    run_id: str = Field(primary_key=True)
    template_id: str = Field(index=True)
    form_path: str
    summary_json: str = "{}"
    patches_json: str = "[]"
    created_at: str = Field(default_factory=now_iso)
