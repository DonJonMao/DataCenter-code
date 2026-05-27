from __future__ import annotations

import re
from typing import Iterable


def normalize_text(text: str) -> str:
    cleaned = re.sub(r"[\s_/|,，。；;:：()（）\[\]【】]+", " ", text.lower())
    return cleaned.strip()


def _ascii_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9\.\+#]+", normalize_text(text))


def _cjk_tokens(text: str) -> list[str]:
    chars = [char for char in text if "\u4e00" <= char <= "\u9fff"]
    bigrams = ["".join(chars[index : index + 2]) for index in range(len(chars) - 1)]
    return chars + bigrams


def token_set(text: str) -> set[str]:
    normalized = normalize_text(text)
    tokens = set(_ascii_tokens(normalized))
    tokens.update(_cjk_tokens(text))
    return {token for token in tokens if token}


def similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if normalize_text(left) == normalize_text(right):
        return 1.0
    left_tokens = token_set(left)
    right_tokens = token_set(right)
    if not left_tokens or not right_tokens:
        return 0.0
    intersection = len(left_tokens & right_tokens)
    union = len(left_tokens | right_tokens)
    return intersection / union if union else 0.0


def best_match(query: str, candidates: Iterable[str]) -> tuple[str | None, float]:
    best_candidate = None
    best_score = 0.0
    for candidate in candidates:
        score = similarity(query, candidate)
        if score > best_score:
            best_candidate = candidate
            best_score = score
    return best_candidate, best_score
