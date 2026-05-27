from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from datacenter_rag.filling_engine.direct_answer import (
    DirectAnswerCandidate,
    answer_is_compatible,
    answer_is_short_binary,
    question_requires_detailed_answer,
)
from datacenter_rag.filling_engine.llm_answer import LLMAnswerBuilder
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.llm.providers import ChatMessage, SupportsLLM
from datacenter_rag.retrieval.models import RetrievedBlock


@dataclass
class MASAnswerDecision:
    answer: str | None
    confidence: float
    abstain: bool
    answer_status: str = "none"
    used_hits: list[RetrievedBlock] = field(default_factory=list)
    used_block_indices: list[int] = field(default_factory=list)
    missing_subquestions: list[str] = field(default_factory=list)
    reasoning_summary: str = ""
    review_reason: str | None = None
    subquestion_coverage: dict[str, list[int]] = field(default_factory=dict)
    strategy: str = "mas_debate_judge"


class MASAnswerBuilder:
    def __init__(self, llm_client: SupportsLLM, *, max_blocks: int = 5) -> None:
        self.llm_client = llm_client
        self.max_blocks = max_blocks
        self._helper = LLMAnswerBuilder(llm_client, max_blocks=max_blocks)

    def build(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        heuristic_candidate: DirectAnswerCandidate | None = None,
    ) -> MASAnswerDecision | None:
        if not block_hits:
            return None
        limited_hits = block_hits[: self.max_blocks]
        proposer_payload = self._run_json(
            self._build_proposer_messages(field, limited_hits, heuristic_candidate=heuristic_candidate)
        )
        if proposer_payload is None:
            return None
        skeptic_payload = self._run_json(
            self._build_skeptic_messages(
                field,
                limited_hits,
                proposer_payload=proposer_payload,
                heuristic_candidate=heuristic_candidate,
            )
        )
        if skeptic_payload is None:
            skeptic_payload = {}
        judge_payload = self._run_json(
            self._build_judge_messages(
                field,
                limited_hits,
                proposer_payload=proposer_payload,
                skeptic_payload=skeptic_payload,
                heuristic_candidate=heuristic_candidate,
            )
        )
        if judge_payload is None:
            return None
        return self._build_decision(
            field,
            limited_hits,
            judge_payload=judge_payload,
            heuristic_candidate=heuristic_candidate,
        )

    def _run_json(self, messages: list[ChatMessage]) -> dict[str, Any] | None:
        try:
            response = self.llm_client.generate(messages)
        except RuntimeError:
            return None
        except Exception:
            return None
        payload = self._helper._parse_json_payload(response.text)
        if not isinstance(payload, dict):
            return None
        return payload

    def _build_decision(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        judge_payload: dict[str, Any],
        heuristic_candidate: DirectAnswerCandidate | None,
    ) -> MASAnswerDecision:
        used_block_indices = self._normalize_indices(judge_payload.get("used_block_indices"), len(block_hits))
        used_hits = [block_hits[index] for index in used_block_indices]
        answer = self._helper._normalize_answer(field.display_name, str(judge_payload.get("answer", "")))
        abstain = self._coerce_bool(judge_payload.get("abstain"))
        answer_status = self._normalize_answer_status(judge_payload.get("answer_status"))
        missing_subquestions = self._normalize_string_list(judge_payload.get("missing_subquestions"))
        reasoning_summary = str(judge_payload.get("reasoning_summary", "")).strip()
        review_reason = str(judge_payload.get("review_reason", "")).strip() or None
        subquestion_coverage = self._normalize_coverage(
            judge_payload.get("subquestion_coverage"),
            len(block_hits),
        )

        support_text = " ".join(hit.record.text for hit in used_hits) if used_hits else " ".join(
            hit.record.text for hit in block_hits
        )
        if answer and not answer_is_compatible(field.display_name, answer, support_text):
            abstain = True
            review_reason = review_reason or "MAS answer is not compatible with the cited evidence."
            answer = None
        if answer and question_requires_detailed_answer(field.display_name) and answer_is_short_binary(answer):
            abstain = True
            review_reason = review_reason or "MAS answer is too short for a detail-oriented field."
            answer = None

        if answer:
            if answer_status == "none":
                answer_status = "partial" if missing_subquestions else "complete"
        else:
            answer_status = "none"

        if abstain or not answer:
            if (
                heuristic_candidate is not None
                and answer_is_compatible(field.display_name, heuristic_candidate.value, support_text)
                and (
                    not question_requires_detailed_answer(field.display_name)
                    or not answer_is_short_binary(heuristic_candidate.value)
                    or heuristic_candidate.value == "不涉及"
                )
            ):
                fallback_status = "partial" if missing_subquestions else "complete"
                confidence = max(
                    self._blend_confidence(
                        judge_payload.get("confidence"),
                        used_hits or [heuristic_candidate.primary_hit],
                        heuristic_candidate=heuristic_candidate,
                        answer=heuristic_candidate.value,
                    ),
                    min(0.90, heuristic_candidate.confidence - 0.02),
                )
                return MASAnswerDecision(
                    answer=heuristic_candidate.value,
                    confidence=confidence,
                    abstain=False,
                    answer_status=fallback_status,
                    used_hits=used_hits or [heuristic_candidate.primary_hit],
                    used_block_indices=used_block_indices
                    or [self._resolve_block_index_from_hit(block_hits, heuristic_candidate.primary_hit)],
                    missing_subquestions=missing_subquestions,
                    reasoning_summary=reasoning_summary
                    or (
                        "MAS judge留空，但启发式候选已被证据直接支撑，保留该候选。"
                        if fallback_status == "complete"
                        else "MAS judge未能完整回表，但启发式候选已覆盖主要结论，保留为人工复核候选。"
                    ),
                    review_reason=review_reason,
                    subquestion_coverage=subquestion_coverage,
                    strategy=(
                        "mas_debate_judge_heuristic_fallback"
                        if fallback_status == "complete"
                        else "mas_debate_judge_partial_fallback"
                    ),
                )

            confidence = self._blend_confidence(
                judge_payload.get("confidence"),
                used_hits or block_hits[:1],
                heuristic_candidate=heuristic_candidate,
                answer=None,
            )
            final_reason = review_reason or reasoning_summary or "MAS judge abstained due to insufficient evidence."
            return MASAnswerDecision(
                answer=None,
                confidence=confidence,
                abstain=True,
                answer_status="none",
                used_hits=used_hits,
                used_block_indices=used_block_indices,
                missing_subquestions=missing_subquestions,
                reasoning_summary=reasoning_summary,
                review_reason=final_reason,
                subquestion_coverage=subquestion_coverage,
            )

        confidence = self._blend_confidence(
            judge_payload.get("confidence"),
            used_hits or block_hits[:1],
            heuristic_candidate=heuristic_candidate,
            answer=answer,
        )
        return MASAnswerDecision(
            answer=answer,
            confidence=confidence,
            abstain=answer_status == "none",
            answer_status=answer_status,
            used_hits=used_hits,
            used_block_indices=used_block_indices,
            missing_subquestions=missing_subquestions,
            reasoning_summary=reasoning_summary,
            review_reason=review_reason,
            subquestion_coverage=subquestion_coverage,
        )

    def _blend_confidence(
        self,
        raw_confidence: object,
        used_hits: list[RetrievedBlock],
        *,
        heuristic_candidate: DirectAnswerCandidate | None,
        answer: str | None,
    ) -> float:
        evidence_score = max((hit.score for hit in used_hits), default=0.0)
        synthetic_answer = answer or ""
        return self._helper._blend_confidence(
            raw_confidence,
            evidence_score,
            heuristic_candidate=heuristic_candidate,
            answer=synthetic_answer,
        )

    def _scope_hint_text(self, field: FormField) -> str:
        raw_hints = field.metadata.get("query_scope_hints") if isinstance(field.metadata, dict) else None
        if not isinstance(raw_hints, list):
            return "无"
        hints = [str(item).strip() for item in raw_hints if str(item).strip()]
        if not hints:
            return "无"
        return " | ".join(dict.fromkeys(hints))

    def _build_proposer_messages(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        heuristic_candidate: DirectAnswerCandidate | None,
    ) -> list[ChatMessage]:
        row_context = " | ".join(item for item in field.row_context if item.strip()) or "无"
        scope_hint_text = self._scope_hint_text(field)
        heuristic_hint = heuristic_candidate.value if heuristic_candidate is not None else "无"
        evidence_text = "\n\n".join(self._helper._format_block(index, hit) for index, hit in enumerate(block_hits))
        system_prompt = (
            "你是工勘单 MAS 的 Combiner。"
            "你的任务是在给定 top-k 证据块内，拆解问题、识别哪些证据块可以组合回答问题。"
            "只能使用给定证据，不允许引入外部常识。"
            "返回严格 JSON，不要输出 markdown。"
            '{"candidate_answer":"","used_block_indices":[0],"subquestions":[""],'
            '"subquestion_coverage":{"子问题":[0]},"missing_subquestions":[""],'
            '"insufficient":false,"reasoning_summary":""}。'
            "如果证据不够，candidate_answer 设为空字符串，insufficient 设为 true。"
            "对于简单的是/否题、数量题、地址题、配置题，只要某个证据块或表格行已经直接给出答案，就应提出该答案，不要因为措辞不是原问题的逐字复述而保守留空。"
            "对于机房环境和配套设施类问题，主机房、通信机房、机房这类同层级表述默认可视为同一机房环境主体；只有证据明确指向不同楼宇、不同房间编号或不同区域时，才算主体错配。"
            "如果检索范围提示中包含具体楼栋、房间或站点主体，而证据同时出现园区总量、多栋楼信息或总述信息，必须优先提出与范围提示完全匹配的那一段，不得用园区总量替代具体楼栋信息。"
        )
        user_prompt = (
            f"字段问题: {field.display_name}\n"
            f"工作表: {field.sheet_name}\n"
            f"同行上下文: {row_context}\n"
            f"检索范围提示: {scope_hint_text}\n"
            f"启发式候选答案: {heuristic_hint}\n"
            f"输出风格要求: {self._helper._style_hint(field.display_name)}\n"
            f"证据约束: {self._helper._guardrail_hint(field.display_name)}\n\n"
            "请先拆子问题，再判断哪些 block 可以组合回答。若题目是简单事实题，也要指出使用了哪个 block。\n"
            "若启发式候选答案与证据一致，可以直接把它作为高优先候选。\n\n"
            f"{evidence_text}"
        )
        return [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

    def _build_skeptic_messages(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        proposer_payload: dict[str, Any],
        heuristic_candidate: DirectAnswerCandidate | None,
    ) -> list[ChatMessage]:
        row_context = " | ".join(item for item in field.row_context if item.strip()) or "无"
        scope_hint_text = self._scope_hint_text(field)
        heuristic_hint = heuristic_candidate.value if heuristic_candidate is not None else "无"
        evidence_text = "\n\n".join(self._helper._format_block(index, hit) for index, hit in enumerate(block_hits))
        system_prompt = (
            "你是工勘单 MAS 的 Skeptic。"
            "你的任务是找出 Combiner 方案的漏洞，只能依据给定证据。"
            "重点检查：主体是否错配、答案类型是否错误、复合问句是否遗漏子问题、所选 block 是否只能算相关而不能算证明。"
            "不要因为证据没有逐字复述问题原句就阻断；简单字段语义等价即可，只有缺少关键实体、关键数值或关键子问题时才阻断。"
            "对于机房环境和配套设施类问题，不要把主机房、通信机房、机房这类同层级环境表述直接判成主体错配；除非证据明确指向不同楼宇、不同房间编号或不同区域。"
            "如果检索范围提示中包含具体楼栋、房间或站点主体，而候选答案引用的是园区总量、楼群总述或其他楼栋信息，应判定为主体未对齐。"
            "返回严格 JSON，不要输出 markdown。"
            '{"accept_candidate":false,"blocking_issues":[""],"missing_subquestions":[""],'
            '"invalid_block_indices":[0],"reasoning_summary":""}。'
        )
        user_prompt = (
            f"字段问题: {field.display_name}\n"
            f"工作表: {field.sheet_name}\n"
            f"同行上下文: {row_context}\n"
            f"检索范围提示: {scope_hint_text}\n"
            f"启发式候选答案: {heuristic_hint}\n"
            f"输出风格要求: {self._helper._style_hint(field.display_name)}\n"
            f"证据约束: {self._helper._guardrail_hint(field.display_name)}\n\n"
            f"Combiner 输出:\n{proposer_payload}\n\n"
            "请严格找问题，不要替它润色。如果关键子问题缺证据，要明确指出。\n\n"
            f"{evidence_text}"
        )
        return [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

    def _build_judge_messages(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
        *,
        proposer_payload: dict[str, Any],
        skeptic_payload: dict[str, Any],
        heuristic_candidate: DirectAnswerCandidate | None,
    ) -> list[ChatMessage]:
        row_context = " | ".join(item for item in field.row_context if item.strip()) or "无"
        scope_hint_text = self._scope_hint_text(field)
        heuristic_hint = heuristic_candidate.value if heuristic_candidate is not None else "无"
        evidence_text = "\n\n".join(self._helper._format_block(index, hit) for index, hit in enumerate(block_hits))
        system_prompt = (
            "你是工勘单 MAS 的 Judge。"
            "你只负责输出最终裁决，不得引入证据之外的新事实。"
            "如果 top-k 证据不适合回答问题，或者完全没有形成候选，必须 abstain。"
            "但对于简单事实题、是/否题、数量题、地址题，只要一个证据块已经直接支撑答案，或启发式候选与证据一致，就应该回答，不要机械 abstain。"
            "如果 top-k 已有主要线索，但复合问句仍有一部分子问题缺口，应该输出 answer_status=partial，并给出最可复核的候选答案，而不是直接留空。"
            "对于机房环境和配套设施类问题，主机房、通信机房、机房这类同层级表述默认可互相支撑；只有出现明确的楼宇、房间编号或区域冲突时才应以主体错配为由 abstain。"
            "如果检索范围提示中包含具体楼栋、房间或站点主体，而证据同时出现园区总述或多楼栋信息，最终答案必须优先回填与该范围提示完全匹配的主体，不得回填园区总量。"
            "返回严格 JSON，不要输出 markdown。"
            '{"answer":"","abstain":false,"confidence":0.0,"used_block_indices":[0],'
            '"answer_status":"complete","missing_subquestions":[""],"subquestion_coverage":{"子问题":[0]},"reasoning_summary":"",'
            '"review_reason":""}。'
            "answer_status 只能取 complete / partial / none。"
            "如果不应填写，answer 设为空字符串，answer_status 设为 none，abstain 设为 true。"
        )
        user_prompt = (
            f"字段问题: {field.display_name}\n"
            f"工作表: {field.sheet_name}\n"
            f"同行上下文: {row_context}\n"
            f"检索范围提示: {scope_hint_text}\n"
            f"启发式候选答案: {heuristic_hint}\n"
            f"输出风格要求: {self._helper._style_hint(field.display_name)}\n"
            f"证据约束: {self._helper._guardrail_hint(field.display_name)}\n\n"
            f"Combiner 输出:\n{proposer_payload}\n\n"
            f"Skeptic 输出:\n{skeptic_payload}\n\n"
            "请综合判断：哪些 block 真正能作为证据，答案是否可回表。语义等价、表头补全、表格行继承标题都算有效支撑；只有完全没有候选时才给 none。若已有主要结论但还缺部分子问题，请给 partial。机房环境类问题里，主机房/通信机房/机房默认属于同层级环境表述。\n\n"
            f"{evidence_text}"
        )
        return [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

    def _normalize_indices(self, raw_value: object, candidate_count: int) -> list[int]:
        if not isinstance(raw_value, list):
            return []
        indices: list[int] = []
        for item in raw_value:
            try:
                index = int(item)
            except (TypeError, ValueError):
                continue
            if 0 <= index < candidate_count and index not in indices:
                indices.append(index)
        return indices

    def _normalize_string_list(self, raw_value: object) -> list[str]:
        if not isinstance(raw_value, list):
            return []
        items: list[str] = []
        for item in raw_value:
            text = str(item).strip()
            if text and text not in items:
                items.append(text)
        return items

    def _normalize_coverage(self, raw_value: object, candidate_count: int) -> dict[str, list[int]]:
        if not isinstance(raw_value, dict):
            return {}
        normalized: dict[str, list[int]] = {}
        for key, value in raw_value.items():
            label = str(key).strip()
            if not label:
                continue
            indices = self._normalize_indices(value, candidate_count)
            normalized[label] = indices
        return normalized

    def _coerce_bool(self, raw_value: object) -> bool:
        if isinstance(raw_value, bool):
            return raw_value
        text = str(raw_value).strip().lower()
        return text in {"true", "1", "yes", "y", "是"}

    def _normalize_answer_status(self, raw_value: object) -> str:
        text = str(raw_value).strip().lower()
        if text in {"complete", "partial", "none"}:
            return text
        return "none"

    def _resolve_block_index_from_hit(self, block_hits: list[RetrievedBlock], target_hit: RetrievedBlock) -> int:
        for index, hit in enumerate(block_hits):
            if hit.record.block_id == target_hit.record.block_id:
                return index
        return 0
