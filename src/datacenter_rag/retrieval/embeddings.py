from __future__ import annotations

import math
from hashlib import md5

from datacenter_rag.llm.providers import SupportsEmbedding
from datacenter_rag.utils.text import token_set


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def _token_index(token: str, dim: int) -> tuple[int, float]:
    digest = md5(token.encode("utf-8")).digest()
    index = int.from_bytes(digest[:4], "big") % dim
    sign = 1.0 if digest[4] % 2 == 0 else -1.0
    return index, sign


def hashed_embedding(text: str, dim: int = 256) -> list[float]:
    vector = [0.0] * dim
    for token in token_set(text):
        index, sign = _token_index(token, dim)
        vector[index] += sign
    return _normalize(vector)


class EmbeddingService:
    def __init__(self, client: SupportsEmbedding, *, fallback_dim: int = 256) -> None:
        self.client = client
        self.fallback_dim = fallback_dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return self.client.embed(texts)
        except RuntimeError:
            return [hashed_embedding(text, dim=self.fallback_dim) for text in texts]

