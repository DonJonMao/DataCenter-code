from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from datacenter_rag.document_ir.models import BlockLocation, BlockType


@dataclass
class SectionRecord:
    section_id: str
    document_id: str
    file_name: str
    title: str
    section_path: list[str]
    block_ids: list[str]
    search_text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class BlockRecord:
    block_id: str
    document_id: str
    file_name: str
    section_id: str
    section_path: list[str]
    block_type: BlockType
    text: str
    location: BlockLocation
    metadata: dict[str, Any]
    search_text: str
    order_index: int


@dataclass
class RetrievedSection:
    record: SectionRecord
    score: float


@dataclass
class RetrievedBlock:
    record: BlockRecord
    score: float
    block_score: float
    section_score: float
    rerank_score: float = 0.0
    matched_query: str = ""
    query_occurrences: int = 1
    is_neighbor_expanded: bool = False
    expansion_source_block_id: str | None = None
