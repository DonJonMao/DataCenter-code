from __future__ import annotations

import json
import re

from datacenter_rag.filling_engine.direct_answer import (
    DirectAnswerCandidate,
    answer_is_compatible,
    answer_is_short_binary,
    binary_labels,
    canonicalize_answer_for_question,
    question_requires_detailed_answer,
    question_requires_structured_value,
)
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.llm.providers import ChatMessage, SupportsLLM
from datacenter_rag.retrieval.models import RetrievedBlock

_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


class LLMAnswerBuilder:
    def __init__(self, llm_client: SupportsLLM, *, max_blocks: int = 4) -> None:
        self.llm_client = llm_client
        self.max_blocks = max_blocks

    def build(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        heuristic_candidate: DirectAnswerCandidate | None = None,
    ) -> DirectAnswerCandidate | None:
        if not block_hits:
            return None
        limited_hits = block_hits[: self.max_blocks]
        messages = self._build_messages(field, limited_hits, heuristic_candidate=heuristic_candidate)
        try:
            response = self.llm_client.generate(messages)
        except RuntimeError:
            return None
        except Exception:
            return None

        payload = self._parse_json_payload(response.text)
        if payload is None:
            return None

        answer = self._normalize_answer(field.display_name, str(payload.get("answer", "")))
        if not answer:
            return None

        source_block_index = self._resolve_block_index(payload.get("source_block_index"), len(limited_hits))
        primary_hit = limited_hits[source_block_index] if source_block_index is not None else limited_hits[0]
        if not answer_is_compatible(field.display_name, answer, primary_hit.record.text):
            return None
        if question_requires_detailed_answer(field.display_name) and answer_is_short_binary(answer):
            return None
        confidence = self._blend_confidence(
            payload.get("confidence"),
            primary_hit.score,
            heuristic_candidate=heuristic_candidate,
            answer=answer,
        )
        return DirectAnswerCandidate(
            value=answer,
            confidence=confidence,
            primary_hit=primary_hit,
            strategy="llm_json_extract",
        )

    def _build_messages(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        heuristic_candidate: DirectAnswerCandidate | None,
    ) -> list[ChatMessage]:
        row_context = " | ".join(item for item in field.row_context if item.strip()) or "无"
        heuristic_hint = heuristic_candidate.value if heuristic_candidate is not None else "无"
        evidence_text = "\n\n".join(self._format_block(index, hit) for index, hit in enumerate(block_hits))
        system_prompt = (
            "你是工勘单回表助手。只能依据给定证据抽取答案，不能补充外部常识。"
            "返回严格 JSON 对象，不要使用 markdown，不要输出任何额外解释。"
            'JSON schema: {"answer": "", "confidence": 0.0, "source_block_index": 0}。'
            "如果证据不足，answer 设为空字符串，confidence 设为 0，source_block_index 设为 -1。"
            "如果字段要求周期、记录、收费、端口限制、扩容机制、注明信息等细节，answer 必须保留完整条件短句，不能压缩成是/否/有/无；缺少这些细节就留空。"
        )
        user_prompt = (
            f"字段问题: {field.display_name}\n"
            f"工作表: {field.sheet_name}\n"
            f"同行上下文: {row_context}\n"
            f"启发式候选答案: {heuristic_hint}\n"
            f"输出风格要求: {self._style_hint(field.display_name)}\n"
            f"证据约束: {self._guardrail_hint(field.display_name)}\n\n"
            "证据块如下，请只基于这些证据回答:\n"
            f"{evidence_text}"
        )
        return [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

    def _format_block(self, index: int, hit: RetrievedBlock) -> str:
        section_path = " > ".join(hit.record.section_path) or "ROOT"
        lines = [
            f"[{index}] score={hit.score:.3f}",
            f"section={section_path}",
            f"block_type={hit.record.block_type.value}",
            f"text={hit.record.text.strip()[:800]}",
        ]
        cells = hit.record.metadata.get("cells")
        if isinstance(cells, dict):
            rendered_cells = " | ".join(
                f"{coordinate}={str(value).strip()}"
                for coordinate, value in cells.items()
                if str(value).strip()
            )
            if rendered_cells:
                lines.append(f"cells={rendered_cells[:800]}")
        return "\n".join(lines)

    def _parse_json_payload(self, text: str) -> dict | None:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        candidates = [cleaned]
        match = _JSON_OBJECT_RE.search(cleaned)
        if match is not None:
            candidates.insert(0, match.group(0))
        for candidate in candidates:
            try:
                payload = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
        return None

    def _resolve_block_index(self, raw_value: object, candidate_count: int) -> int | None:
        try:
            index = int(raw_value)
        except (TypeError, ValueError):
            return None
        if 0 <= index < candidate_count:
            return index
        return None

    def _blend_confidence(
        self,
        raw_confidence: object,
        evidence_score: float,
        *,
        heuristic_candidate: DirectAnswerCandidate | None,
        answer: str,
    ) -> float:
        try:
            llm_confidence = float(raw_confidence)
        except (TypeError, ValueError):
            llm_confidence = 0.0
        llm_confidence = min(1.0, max(0.0, llm_confidence))
        blended = llm_confidence * 0.65 + max(0.0, evidence_score) * 0.35
        if heuristic_candidate is not None and heuristic_candidate.value == answer:
            blended = max(blended, min(0.95, heuristic_candidate.confidence + 0.05))
        return min(1.0, max(0.0, blended))

    def _style_hint(self, question: str) -> str:
        if question_requires_detailed_answer(question):
            return "这是细则题，若证据明确，输出可直接回表的完整短句，不要缩成是/否/有/无。"
        if question_requires_structured_value(question):
            return "这是结构化取值字段，必须输出实际字段值，如名称、地址、型号、容量、配置、架构等；不要只写是/否/有/无/满足。"
        yes_value, no_value = binary_labels(question)
        if yes_value is not None and no_value is not None:
            return f"若证据明确，优先输出 {yes_value} 或 {no_value}。"
        return "若不是是非题，只输出可直接写入单元格的最短短语。"

    def _guardrail_hint(self, question: str) -> str:
        hints: list[str] = []
        if question_requires_structured_value(question):
            hints.append("名称/地址/型号/容量/配置/架构等字段必须返回具体值，不能只返回是/否/有/无/满足要求。")
        if "地址" in question:
            hints.append("地址题必须返回实际地址短语，至少应包含省/市/区/路/号/位于等定位信息。")
        if "等保" in question:
            hints.append("等保题必须看到等保等级或等级保护字样后才能回答。")
        if "精密空调" in question:
            hints.append("只有证据明确出现“精密空调”或“无精密空调/未配置精密空调”时才能回答。")
        if "柴油发电机" in question and any(token in question for token in ("10KV", "400V", "中压", "低压")):
            hints.append("必须看到“柴油发电机”以及对应电压等级后才能回答。")
        if "端口" in question:
            hints.append("必须看到端口号、备案条件或端口限制策略后才能回答。")
        if "北向接口" in question:
            hints.append("必须看到北向接口、接口开放、对接接入或实时传输机制后才能回答。")
        if "巡检" in question and "整改" in question:
            hints.append("必须同时看到巡检和整改信息后才能回答。")
        if "周报" in question and "月报" in question:
            hints.append("必须同时看到周报和月报信息后才能回答。")
        if "ddos" in question.lower() or "DDOS" in question:
            hints.append("若问题问收费，必须同时看到收费或增值服务信息。")
        if "运营商" in question:
            hints.append("不能把表头、证明材料等词当成答案。")
        return " ".join(hints) or "证据里缺关键术语时返回空答案。"

    def _normalize_answer(self, question: str, answer: str) -> str | None:
        normalized = answer.strip().strip('`"\' ')
        normalized = normalized.replace("\n", " ").strip(" ，。；;：:")
        if not normalized:
            return None
        lowered = normalized.lower()
        if lowered in {"null", "none", "n/a", "unknown"}:
            return None
        canonical = canonicalize_answer_for_question(question, normalized)
        if canonical and canonical != normalized:
            normalized = canonical
        if normalized in {
            "是",
            "否",
            "有",
            "无",
            "可以",
            "不可以",
            "满足要求",
            "不满足要求",
            "存在",
            "不存在",
            "不涉及",
        }:
            if (
                (question_requires_detailed_answer(question) or question_requires_structured_value(question))
                and answer_is_short_binary(normalized)
                and normalized != "不涉及"
            ):
                return None
            return normalized

        if question_requires_detailed_answer(question):
            if answer_is_short_binary(normalized):
                return None
            return normalized[:96].strip() or None

        if question_requires_structured_value(question):
            if answer_is_short_binary(normalized):
                return None
            return normalized[:96].strip() or None

        yes_value, no_value = binary_labels(question)
        negative_tokens = ("不具备", "不存在", "不满足", "不提供", "无", "否", "未", "不可", "不可以")
        positive_tokens = ("具备", "满足", "支持", "开放", "可以", "有", "是", "符合", "采用", "配置", "存在")
        if yes_value is not None and any(token in normalized for token in negative_tokens):
            return no_value
        if yes_value is not None and any(token in normalized for token in positive_tokens):
            return yes_value
        if yes_value is not None and len(normalized) > 20:
            return None
        return normalized[:48].strip() or None
