from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class FormField(BaseModel):
    field_id: str
    sheet_name: str
    cell_coordinate: str
    display_name: str
    row_index: int
    row_context: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    slot_code: str | None = None
    mapping_confidence: float = 0.0
    required: bool = False
    risk_level: str = "medium"


class FormTemplate(BaseModel):
    template_id: str
    file_name: str
    file_path: str
    sheet_names: list[str]
    fields: list[FormField] = Field(default_factory=list)
