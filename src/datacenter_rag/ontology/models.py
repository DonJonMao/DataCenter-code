from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ScopeStatus(str, Enum):
    EXACT = "exact"
    INHERITED = "inherited"
    AMBIGUOUS = "ambiguous"
    UNSCOPED = "unscoped"


class ValueType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    BOOL = "bool"
    RANGE = "range"
    JSON = "json"
    ENUM = "enum"


class Entity(BaseModel):
    entity_id: str
    entity_type: str
    canonical_name: str
    aliases: list[str] = Field(default_factory=list)
    parent_entity_id: str | None = None
    status: str = "high-confidence"
    source_documents: list[str] = Field(default_factory=list)
    notes: str | None = None


class SlotPolicy(BaseModel):
    slot_code: str
    display_name: str
    aliases: list[str] = Field(default_factory=list)
    value_type: ValueType | str
    default_scope_level: str
    allow_inheritance: bool = False
    auto_fill_strategy: str = "manual_only"
    risk_level: str = "medium"


class GlossaryTerm(BaseModel):
    term: str
    normalized_term: str
    term_type: str
    definition: str
    aliases: list[str] = Field(default_factory=list)
    related_slot_codes: list[str] = Field(default_factory=list)
    status: str = "high-confidence"


class ExemplarCase(BaseModel):
    exemplar_id: str
    slot_code: str
    display_name: str
    example_input: str
    example_output: str
    notes: str | None = None


class EntityRelation(BaseModel):
    relation_id: str
    source_entity_id: str
    target_entity_id: str
    relation_type: str
    metadata: dict[str, Any] = Field(default_factory=dict)
