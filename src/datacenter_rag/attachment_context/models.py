from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AttachmentAnchor(BaseModel):
    anchor_id: str
    parent_document_id: str
    parent_block_id: str
    attachment_name: str
    metadata: dict[str, Any] = Field(default_factory=dict)
