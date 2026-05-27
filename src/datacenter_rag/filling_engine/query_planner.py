from __future__ import annotations

from dataclasses import dataclass
import re

from datacenter_rag.filling_engine.llm_answer import LLMAnswerBuilder
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.llm.providers import ChatMessage, SupportsLLM

_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9/+._-]*")
_SPACE_RE = re.compile(r"\s+")
_QUESTION_TOKEN_RE = re.compile(r"(是否|有无|有没有|能否|可否|是不是)")
_PUNCT_RE = re.compile(r"[，。；：！？,.!?:()\[\]【】“”\"'`]+")


def normalize_phrase_query(text: str) -> str:
    normalized = text.strip()
    if not normalized:
        return ""
    normalized = _QUESTION_TOKEN_RE.sub(" ", normalized)
    normalized = normalized.replace("（", " ").replace("）", " ")
    normalized = normalized.replace("、", " ").replace("-", " ")
    normalized = _PUNCT_RE.sub(" ", normalized)
    normalized = _SPACE_RE.sub(" ", normalized).strip()
    return normalized


@dataclass
class QueryPlan:
    query_variants: list[str]
    strategy: str = "llm_query_planner"


class QueryPlanner:
    def __init__(self, llm_client: SupportsLLM, *, min_variants: int = 4, max_variants: int = 5) -> None:
        self.llm_client = llm_client
        self.min_variants = min_variants
        self.max_variants = max_variants
        self._helper = LLMAnswerBuilder(llm_client)

    def build(self, field: FormField, *, fallback_variants: list[str] | None = None) -> QueryPlan | None:
        messages = self._build_messages(field)
        try:
            response = self.llm_client.generate(messages)
        except RuntimeError:
            return None
        except Exception:
            return None

        payload = self._helper._parse_json_payload(response.text)
        if not isinstance(payload, dict):
            return None

        raw_variants = payload.get("query_variants")
        if not isinstance(raw_variants, list):
            return None

        query_variants = self._normalize_variants(
            field,
            raw_variants,
            fallback_variants=fallback_variants or [],
        )
        if len(query_variants) < self.min_variants:
            return None
        return QueryPlan(query_variants=query_variants)

    def _build_messages(self, field: FormField) -> list[ChatMessage]:
        row_context = " | ".join(item.strip() for item in field.row_context if item.strip()) or "无"
        slot_code = field.slot_code or "无"
        scope_hints = field.metadata.get("query_scope_hints") if isinstance(field.metadata, dict) else None
        scope_hint_text = " | ".join(str(item).strip() for item in scope_hints if str(item).strip()) if isinstance(scope_hints, list) else "无"
        system_prompt = (
            "你是工勘知识库检索 query planner。"
            "你的任务不是回答问题，只把字段问题改写成检索 query_variants，供 section -> sub-section -> block 分层检索使用。"
            "返回严格 JSON 对象，不要 markdown，不要解释，不要额外文本。"
            'JSON schema: {"query_variants":["","","",""]}。'
            "必须返回 4 到 5 条 query_variants。"
            "每条 query_variant 都必须是短语型检索串，不要写成问句，不要写成完整陈述句。"
            "每条 query_variant 应尽量短、可检索、信息密度高，优先拆成 2 到 4 个语义短语块，并用单个空格分隔。"
            "优先复用原问题和上下文里的原词，不要做跨领域术语扩写。"
            "禁止引入原问题、工作表、同行上下文里没有出现过的英文缩写、设备别名、型号或新实体。"
            "不要输出空字符串，不要重复，不要编造原问题中没有出现的楼宇、数值、地点或设备。"
            "如果给出了检索范围提示，优先保留该范围实体，不要丢掉楼栋/站点主体。"
        )
        user_prompt = (
            f"字段问题: {field.display_name}\n"
            f"工作表: {field.sheet_name}\n"
            f"同行上下文: {row_context}\n"
            f"检索范围提示: {scope_hint_text}\n"
            f"slot_code: {slot_code}\n\n"
            "请输出 query_variants JSON。"
        )
        return [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

    def _normalize_variants(
        self,
        field: FormField,
        raw_variants: list[object],
        *,
        fallback_variants: list[str],
    ) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        allowed_latin_tokens = self._allowed_latin_tokens(field, fallback_variants=fallback_variants)

        def add(value: str, *, enforce_source_latin_tokens: bool) -> None:
            normalized = normalize_phrase_query(value)
            if not normalized or normalized in seen:
                return
            if len(normalized) > 96:
                normalized = normalized[:96].rstrip()
            if not normalized:
                return
            if enforce_source_latin_tokens and self._contains_unsupported_latin_token(
                normalized,
                allowed_tokens=allowed_latin_tokens,
            ):
                return
            seen.add(normalized)
            deduped.append(normalized)

        for item in raw_variants:
            if isinstance(item, str):
                add(item, enforce_source_latin_tokens=True)
        for item in fallback_variants:
            add(item, enforce_source_latin_tokens=False)
        if len(deduped) < self.min_variants:
            add(field.display_name, enforce_source_latin_tokens=False)
        return deduped[: self.max_variants]

    def _allowed_latin_tokens(self, field: FormField, *, fallback_variants: list[str]) -> set[str]:
        allowed: set[str] = set()
        sources = [
            field.display_name,
            field.sheet_name,
            field.slot_code or "",
            *field.row_context,
            *fallback_variants,
        ]
        for source in sources:
            for token in _LATIN_TOKEN_RE.findall(source):
                normalized = token.strip().lower()
                if normalized:
                    allowed.add(normalized)
        return allowed

    def _contains_unsupported_latin_token(self, text: str, *, allowed_tokens: set[str]) -> bool:
        for token in _LATIN_TOKEN_RE.findall(text):
            normalized = token.strip().lower()
            if normalized and normalized not in allowed_tokens:
                return True
        return False
