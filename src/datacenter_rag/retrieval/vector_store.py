from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import sqlite3
from typing import Protocol

from datacenter_rag.config import VectorStoreSettings


@dataclass
class VectorHit:
    item_id: str
    score: float
    metadata: dict | None = None


class SupportsVectorStore(Protocol):
    def upsert(self, item_id: str, embedding: list[float], metadata: dict | None = None) -> None:
        raise NotImplementedError

    def search(
        self,
        embedding: list[float],
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[VectorHit]:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(left_value * right_value for left_value, right_value in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _metadata_matches(metadata: dict | None, filters: dict[str, object] | None) -> bool:
    if not filters:
        return True
    if metadata is None:
        return False
    for key, expected in filters.items():
        actual = metadata.get(key)
        if isinstance(expected, (set, frozenset, list, tuple)):
            if actual not in expected:
                return False
            continue
        if actual != expected:
            return False
    return True


class InMemoryVectorStore:
    def __init__(self) -> None:
        self._data: dict[str, tuple[list[float], dict | None]] = {}

    def upsert(self, item_id: str, embedding: list[float], metadata: dict | None = None) -> None:
        self._data[item_id] = (embedding, metadata)

    def search(
        self,
        embedding: list[float],
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[VectorHit]:
        hits: list[VectorHit] = []
        for item_id, (candidate_embedding, metadata) in self._data.items():
            if not _metadata_matches(metadata, filters):
                continue
            hits.append(
                VectorHit(
                    item_id=item_id,
                    score=_cosine_similarity(embedding, candidate_embedding),
                    metadata=metadata,
                )
            )
        hits.sort(key=lambda item: item.score, reverse=True)
        return hits[:top_k]

    def clear(self) -> None:
        self._data.clear()


class PlaceholderExternalVectorStore:
    def __init__(self, backend: str) -> None:
        self.backend = backend

    def upsert(self, item_id: str, embedding: list[float], metadata: dict | None = None) -> None:
        raise NotImplementedError(f"{self.backend} backend is configured but not implemented in this stage.")

    def search(
        self,
        embedding: list[float],
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[VectorHit]:
        raise NotImplementedError(f"{self.backend} backend is configured but not implemented in this stage.")

    def clear(self) -> None:
        raise NotImplementedError(f"{self.backend} backend is configured but not implemented in this stage.")


class SQLiteVectorStore:
    def __init__(self, db_path: str | Path, *, collection_name: str) -> None:
        self.db_path = Path(db_path).expanduser()
        self.collection_name = collection_name
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS vector_items (
                    collection_name TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    metadata_json TEXT,
                    PRIMARY KEY (collection_name, item_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_vector_items_collection
                ON vector_items (collection_name)
                """
            )
            connection.commit()

    def upsert(self, item_id: str, embedding: list[float], metadata: dict | None = None) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO vector_items (collection_name, item_id, embedding_json, metadata_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(collection_name, item_id) DO UPDATE SET
                    embedding_json=excluded.embedding_json,
                    metadata_json=excluded.metadata_json
                """,
                (
                    self.collection_name,
                    item_id,
                    json.dumps(embedding),
                    json.dumps(metadata, ensure_ascii=False) if metadata is not None else None,
                ),
            )
            connection.commit()

    def search(
        self,
        embedding: list[float],
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[VectorHit]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT item_id, embedding_json, metadata_json
                FROM vector_items
                WHERE collection_name = ?
                """,
                (self.collection_name,),
            ).fetchall()
        hits: list[VectorHit] = []
        for row in rows:
            metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else None
            if not _metadata_matches(metadata, filters):
                continue
            hits.append(
                VectorHit(
                    item_id=row["item_id"],
                    score=_cosine_similarity(embedding, json.loads(row["embedding_json"])),
                    metadata=metadata,
                )
            )
        hits.sort(key=lambda item: item.score, reverse=True)
        return hits[:top_k]

    def clear(self) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM vector_items WHERE collection_name = ?",
                (self.collection_name,),
            )
            connection.commit()


def build_vector_store(settings: VectorStoreSettings) -> SupportsVectorStore:
    if settings.backend == "inmemory":
        return InMemoryVectorStore()
    if settings.backend == "sqlite":
        local_path = settings.local_path
        if local_path is None:
            raise ValueError("sqlite vector store requires vector_store.local_path to be configured.")
        return SQLiteVectorStore(local_path, collection_name=settings.collection_name)
    if settings.backend in {"pgvector", "milvus"}:
        return PlaceholderExternalVectorStore(settings.backend)
    raise ValueError(f"Unsupported vector store backend: {settings.backend}")
