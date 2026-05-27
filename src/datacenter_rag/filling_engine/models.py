from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class PatchStatus(str, Enum):
    AUTO_FILLED = "auto_filled"
    REVIEW_REQUIRED = "review_required"
    REJECTED = "rejected"


class FieldPatch(BaseModel):
    field_id: str
    sheet_name: str
    cell_coordinate: str
    slot_code: str | None = None
    status: PatchStatus
    value: str | None = None
    confidence: float = 0.0
    source_evidence: list[dict[str, Any]] = Field(default_factory=list)
    review_reason: str | None = None


class FillRun(BaseModel):
    run_id: str
    template_id: str
    form_path: str
    patches: list[FieldPatch] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
