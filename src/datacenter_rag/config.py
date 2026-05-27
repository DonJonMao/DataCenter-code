from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator


class AppMetaSettings(BaseModel):
    name: str = "datacenter-rag"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8010
    log_level: str = "INFO"


class PathSettings(BaseModel):
    project_root: Path
    knowledge_base_dir: Path
    forms_dir: Path
    normalized_dir: Path
    exports_dir: Path
    artifacts_dir: Path
    logs_dir: Path
    entity_seed_path: Path
    slot_seed_path: Path
    glossary_seed_path: Path
    exemplar_seed_path: Path

    @field_validator("*", mode="before")
    @classmethod
    def _coerce_path(cls, value: Any) -> Path:
        return Path(value).expanduser()


class ProviderSettings(BaseModel):
    enabled: bool = False
    provider: str
    base_url: str
    api_key: str = "EMPTY"
    model: str
    timeout_s: float = 60.0
    temperature: float | None = None
    api_style: str = "chat_completions"
    stream: bool = False
    endpoint_path: str | None = None


class RetrievalSettings(BaseModel):
    top_k: int = 5
    section_top_k: int = 3
    section_beam_width: int = 3
    block_top_k: int = 5
    final_rerank_top_k: int = 3
    lexical_weight: float = 0.6
    confidence_weight: float = 0.4


class ParserSettings(BaseModel):
    max_rows_per_sheet: int | None = None
    max_non_empty_cells_per_row: int | None = None
    include_empty_paragraphs: bool = False


class ValidationSettings(BaseModel):
    strict_mode: bool = True
    auto_fill_min_confidence: float = 0.65
    mapper_min_confidence: float = 0.35


class ProvidersSettings(BaseModel):
    llm: ProviderSettings
    embedding: ProviderSettings
    reranker: ProviderSettings


class DatabaseSettings(BaseModel):
    backend: str = "sqlite"
    url: str
    echo: bool = False
    auto_create_tables: bool = True
    pool_pre_ping: bool = True
    local_runtime_dir: Path | None = None

    @field_validator("local_runtime_dir", mode="before")
    @classmethod
    def _coerce_optional_path(cls, value: Any) -> Path | None:
        if value in (None, ""):
            return None
        return Path(value).expanduser()


class VectorStoreSettings(BaseModel):
    backend: str = "inmemory"
    collection_name: str = "datacenter_fact_chunks"
    dim: int = 1024
    host: str = "127.0.0.1"
    port: int = 19530
    use_tls: bool = False
    local_path: Path | None = None

    @field_validator("local_path", mode="before")
    @classmethod
    def _coerce_optional_local_path(cls, value: Any) -> Path | None:
        if value in (None, ""):
            return None
        return Path(value).expanduser()


class AppSettings(BaseModel):
    app: AppMetaSettings
    paths: PathSettings
    providers: ProvidersSettings
    database: DatabaseSettings
    vector_store: VectorStoreSettings = Field(default_factory=VectorStoreSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    parsers: ParserSettings = Field(default_factory=ParserSettings)
    validation: ValidationSettings = Field(default_factory=ValidationSettings)


def _deep_set(data: dict[str, Any], path: list[str], value: Any) -> None:
    current = data
    for part in path[:-1]:
        current = current.setdefault(part, {})
    current[path[-1]] = value


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    overrides = {
        "DATACENTER_RAG_LOG_LEVEL": ["app", "log_level"],
        "DATACENTER_RAG_PROJECT_ROOT": ["paths", "project_root"],
        "DATACENTER_RAG_LLM_ENABLED": ["providers", "llm", "enabled"],
        "DATACENTER_RAG_LLM_BASE_URL": ["providers", "llm", "base_url"],
        "DATACENTER_RAG_LLM_MODEL": ["providers", "llm", "model"],
        "DATACENTER_RAG_LLM_API_KEY": ["providers", "llm", "api_key"],
        "DATACENTER_RAG_LLM_API_STYLE": ["providers", "llm", "api_style"],
        "DATACENTER_RAG_LLM_STREAM": ["providers", "llm", "stream"],
        "DATACENTER_RAG_EMBEDDING_ENABLED": ["providers", "embedding", "enabled"],
        "DATACENTER_RAG_EMBEDDING_BASE_URL": ["providers", "embedding", "base_url"],
        "DATACENTER_RAG_EMBEDDING_MODEL": ["providers", "embedding", "model"],
        "DATACENTER_RAG_EMBEDDING_API_KEY": ["providers", "embedding", "api_key"],
        "DATACENTER_RAG_RERANKER_ENABLED": ["providers", "reranker", "enabled"],
        "DATACENTER_RAG_RERANKER_BASE_URL": ["providers", "reranker", "base_url"],
        "DATACENTER_RAG_RERANKER_MODEL": ["providers", "reranker", "model"],
        "DATACENTER_RAG_RERANKER_API_KEY": ["providers", "reranker", "api_key"],
        "DATACENTER_RAG_DATABASE_URL": ["database", "url"],
        "DATACENTER_RAG_VECTOR_BACKEND": ["vector_store", "backend"],
        "DATACENTER_RAG_VECTOR_LOCAL_PATH": ["vector_store", "local_path"],
    }
    for env_key, path in overrides.items():
        env_value = os.getenv(env_key)
        if env_value:
            _deep_set(data, path, env_value)
    return data


def load_settings(config_path: str | Path | None = None) -> AppSettings:
    path = Path(
        config_path
        or os.getenv("DATACENTER_RAG_CONFIG")
        or "/mnt/nvme/projects/DataCenter/configs/development.yaml"
    )
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    data = _apply_env_overrides(data)
    settings = AppSettings.model_validate(data)
    settings.paths.normalized_dir.mkdir(parents=True, exist_ok=True)
    settings.paths.exports_dir.mkdir(parents=True, exist_ok=True)
    settings.paths.artifacts_dir.mkdir(parents=True, exist_ok=True)
    settings.paths.logs_dir.mkdir(parents=True, exist_ok=True)
    if settings.database.local_runtime_dir is not None:
        settings.database.local_runtime_dir.mkdir(parents=True, exist_ok=True)
    return settings
