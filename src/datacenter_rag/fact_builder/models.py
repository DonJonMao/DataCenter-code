from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from datacenter_rag.ontology.models import ScopeStatus


class EvidenceLocator(BaseModel):
    file_path: str
    sheet: str | None = None
    row: int | None = None
    paragraph_index: int | None = None


class Evidence(BaseModel):
    evidence_id: str
    document_id: str
    block_id: str | None = None
    quote: str
    locator: EvidenceLocator
    metadata: dict[str, Any] = Field(default_factory=dict)


class CanonicalFact(BaseModel):
    fact_id: str
    slot_code: str
    entity_id: str | None = None
    scope_level: str
    scope_status: ScopeStatus = ScopeStatus.EXACT
    scope_confidence: float = 0.8
    candidate_entity_ids: list[str] = Field(default_factory=list)
    scope_reason: str | None = None
    value_type: str
    value: Any
    unit: str | None = None
    normalized_value: Any = None
    raw_value: str
    confidence: float = 0.8
    evidence_ids: list[str] = Field(default_factory=list)
    extraction_method: str = "rule"


class FactBundle(BaseModel):
    facts: list[CanonicalFact] = Field(default_factory=list)
    evidences: list[Evidence] = Field(default_factory=list)
