from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class BlockType(str, Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE_ROW = "table_row"
    SHEET = "sheet"


class BlockLocation(BaseModel):
    sheet_name: str | None = None
    paragraph_index: int | None = None
    row_index: int | None = None


class DocumentBlock(BaseModel):
    block_id: str
    block_type: BlockType
    text: str
    section_id: str | None = None
    section_path: list[str] = Field(default_factory=list)
    location: BlockLocation = Field(default_factory=BlockLocation)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ParseTrace(BaseModel):
    parser_name: str
    warnings: list[str] = Field(default_factory=list)


class DocumentIR(BaseModel):
    document_id: str
    file_name: str
    doc_type: str
    source_path: str
    doc_date: str | None = None
    sheet_names: list[str] = Field(default_factory=list)
    parent_context: dict[str, Any] | None = None
    child_document_ids: list[str] = Field(default_factory=list)
    markdown_snapshot: str | None = None
    blocks: list[DocumentBlock] = Field(default_factory=list)
    parse_trace: ParseTrace

    def full_text(self) -> str:
        return "\n".join(block.text for block in self.blocks if block.text.strip())
