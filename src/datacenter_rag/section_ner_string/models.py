from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from datacenter_rag.document_ir.models import DocumentBlock


@dataclass
class SectionNode:
    section_id: str
    title: str
    section_path: list[str]
    level: int
    parent_section_id: str | None
    source_kind: str
    order_index: int
    direct_blocks: list[DocumentBlock] = field(default_factory=list)
    child_section_ids: list[str] = field(default_factory=list)

    @property
    def is_leaf(self) -> bool:
        return not self.child_section_ids


@dataclass
class SectionHierarchy:
    document_id: str
    root_section_id: str
    nodes_by_id: dict[str, SectionNode]
    ordered_section_ids: list[str]

    def post_order_nodes(self) -> list[SectionNode]:
        return [self.nodes_by_id[section_id] for section_id in self.ordered_section_ids]


class SectionIndexEntry(BaseModel):
    section_id: str
    title: str
    section_path: list[str] = Field(default_factory=list)
    level: int
    parent_section_id: str | None = None
    child_section_ids: list[str] = Field(default_factory=list)
    source_kind: str
    is_leaf: bool = False
    direct_block_ids: list[str] = Field(default_factory=list)
    direct_block_count: int = 0
    direct_text_excerpt: str = ""
    direct_text_truncated: bool = False
    child_index_strings: list[str] = Field(default_factory=list)
    summary: str = ""
    index_terms: list[str] = Field(default_factory=list)
    index_string: str = ""
    prompt_input_hash: str = ""
    llm_model: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class SectionIndexArtifact(BaseModel):
    document_id: str
    file_name: str
    doc_type: str
    source_path: str
    llm_model: str
    entries: list[SectionIndexEntry] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
