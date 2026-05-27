from __future__ import annotations

from pydantic import BaseModel, Field


class KnowledgeDocumentMapping(BaseModel):
    document_id: str
    file_name: str
    source_path: str
    role: str
    original_document_ir_path: str
    section_artifact_path: str
    section_index_document_ir_path: str


class KnowledgeBucket(BaseModel):
    knowledge_base_id: str
    knowledge_base_name: str
    site_name: str
    building_name: str | None = None
    source_paths: list[str] = Field(default_factory=list)
    shared_paths: list[str] = Field(default_factory=list)
    global_paths: list[str] = Field(default_factory=list)


class BuiltKnowledgeBase(BaseModel):
    knowledge_base_id: str
    knowledge_base_name: str
    site_name: str
    building_name: str | None = None
    vector_db_path: str
    section_collection_name: str
    block_collection_name: str
    manifest_path: str
    documents: list[KnowledgeDocumentMapping] = Field(default_factory=list)


class KnowledgeBuildSummary(BaseModel):
    output_dir: str
    document_count: int
    knowledge_base_count: int
    section_artifact_count: int
    knowledge_bases: list[BuiltKnowledgeBase] = Field(default_factory=list)
    errors: list[dict[str, str]] = Field(default_factory=list)
