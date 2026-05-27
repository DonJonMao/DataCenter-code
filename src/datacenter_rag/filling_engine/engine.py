from __future__ import annotations

from dataclasses import dataclass
from hashlib import md5

from datacenter_rag.config import AppSettings, RetrievalSettings
from datacenter_rag.filling_engine.direct_answer import (
    DirectAnswerBuilder,
    DirectAnswerCandidate,
    answer_is_short_binary,
    binary_labels,
    question_requires_detailed_answer,
    question_requires_structured_value,
)
from datacenter_rag.filling_engine.llm_answer import LLMAnswerBuilder
from datacenter_rag.filling_engine.mas_answer import MASAnswerBuilder, MASAnswerDecision
from datacenter_rag.filling_engine.models import FieldPatch, FillRun, PatchStatus
from datacenter_rag.filling_engine.query_planner import QueryPlanner, normalize_phrase_query
from datacenter_rag.form_understanding.models import FormField, FormTemplate
from datacenter_rag.llm.providers import SupportsLLM
from datacenter_rag.retrieval.store import InMemoryKnowledgeBase
from datacenter_rag.validation.rules import RuleValidator


@dataclass
class FillContext:
    entity_id: str | None = None


class FillingEngine:
    def __init__(
        self,
        knowledge_base: InMemoryKnowledgeBase,
        validator: RuleValidator,
        settings: AppSettings,
        llm_client: SupportsLLM | None = None,
    ) -> None:
        self.knowledge_base = knowledge_base
        self.validator = validator
        self.settings = settings
        self.direct_answer_builder = DirectAnswerBuilder()
        self.llm_answer_builder = LLMAnswerBuilder(llm_client) if llm_client is not None else None
        self.query_planner = QueryPlanner(llm_client) if llm_client is not None else None
        self.mas_answer_builder = (
            MASAnswerBuilder(llm_client)
            if llm_client is not None and self.settings.providers.llm.enabled
            else None
        )

    def _query_hint_terms(self, question: str) -> list[str]:
        hints: list[str] = []
        normalized_question = question.lower()
        has_humidity = "恒湿设备" in question or "恒湿" in question
        has_fresh_air = "新风系统" in question or "新风" in question
        if has_humidity:
            hints.extend(["恒湿机", "恒湿"])
        if has_fresh_air:
            hints.extend(["新风系统", "新风"])
        if has_humidity and has_fresh_air:
            hints.extend(["通信机房", "主机房", "机房环境"])
        if "柴油发电机" in question and any(token in question for token in ("10KV", "400V", "中压", "低压", "电压")):
            hints.extend([
                "柴油发电机",
                "柴发",
                "油机",
                "后备应急电源",
                "电压等级",
                "发电输出",
                "10kV",
                "中压",
                "400V",
                "低压",
            ])
        if "地址" in question:
            hints.extend(["位于", "地址", "机房位置", "详细地址", "数据中心位置", "地理位置"])
        if "油库" in question or "油站" in question:
            hints.extend(["油库", "油站", "供油协议", "应急供油协议", "油罐"])
        if any(token in question for token in ("双路供电", "10kV", "10KV", "变电站", "市电", "负载", "载荷")):
            hints.extend(["双路供电", "两路市电", "两路进线", "10kV", "变电站", "供电系统"])
        if any(token in question for token in ("冷却塔补水", "蓄水", "双路水源", "冷却水", "冷冻水")):
            hints.extend(["冷却塔补水", "快速补水", "双路水源", "双路供水", "自备井", "冷却水", "冷冻水", "蓄水"])
        if any(token in question for token in ("精密空调", "空调", "送风", "回风", "温度", "湿度")):
            hints.extend(["机房环境", "空调系统", "温湿度", "送风", "回风"])
        if "视频监控" in question or "监控全覆盖" in question:
            hints.extend(["视频监控系统", "CCTV", "摄像头", "监控存储", "录像"])
        if any(token in question for token in ("动环", "北向接口", "告警", "实时传输")):
            hints.extend(["动环监控", "北向接口", "实时采集", "接入动环系统", "接入监控", "监控告警", "监控平台"])
        if "动环监控系统" in question or ("动环系统" in question and "完善" in question):
            hints.extend(["动环监控系统", "接入动环系统", "动环实时采集", "已接入"])
        if any(token in question for token in ("带宽", "扩容", "平滑扩容", "持续扩容")):
            hints.extend(["带宽能力", "扩容", "客户需求", "持续扩容", "业务发展"])
        if "ddos" in normalized_question:
            hints.extend(["DDoS", "清洗", "抗攻击", "防护", "流量清洗"])
        if "端口" in question and "限制" in question:
            hints.extend(["端口限制", "备案资质", "封堵", "80", "443", "8080"])
        if "网络监控" in question or any(token in question for token in ("流量监控", "丢包", "时延", "拨测")):
            hints.extend(["网络监控", "流量监控", "丢包", "时延", "拨测", "监控"])
        if "入楼管井" in question or "双路由" in question:
            hints.extend(["入楼管井", "双路由", "双V字形", "两套骨干网设备", "两套省网设备", "上联"])
        if any(token in question for token in ("SOP", "MOP", "EOP")):
            hints.extend(["SOP", "MOP", "EOP", "标准操作流程", "维护流程", "应急预案"])
        if any(token in question for token in ("巡检", "整改")):
            hints.extend(["巡检", "整改", "检查", "维护记录"])
        if "巡检" in question and "频率" in question:
            hints.extend(["每日巡检", "机房巡检", "网络巡检", "异常处理", "重保服务"])
        if any(token in question for token in ("故障", "响应", "到现场", "补救措施", "SLA")):
            hints.extend(["故障响应", "到场", "SLA", "紧急补救", "响应时效"])
        if any(token in question for token in ("运营商", "接入", "城域", "骨干")):
            hints.extend(["运营商", "本地接入", "骨干节点", "城域节点"])
        seen: set[str] = set()
        deduped: list[str] = []
        for hint in hints:
            normalized = hint.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            deduped.append(normalized)
        return deduped

    def _is_complex_retrieval_field(self, field: FormField) -> bool:
        question = field.display_name
        if question_requires_detailed_answer(question):
            return True
        if len(question) >= 28:
            return True
        if sum(question.count(token) for token in ("，", "、", "且", "并", "以及")) >= 2:
            return True
        return any(
            token in question
            for token in (
                "注明",
                "包括但不限于",
                "实时传输",
                "扩容",
                "可用性",
                "不可用时间",
                "响应",
                "整改",
                "周期",
                "SLA",
            )
        )

    def _build_query_text(self, field: FormField, *, include_slot_terms: bool = True) -> str:
        parts = [
            *self._query_scope_hints(field),
            field.display_name,
            field.sheet_name,
            *field.row_context,
            *self._query_hint_terms(field.display_name),
        ]
        if (
            include_slot_terms
            and field.slot_code
            and field.mapping_confidence >= self.settings.validation.mapper_min_confidence
        ):
            policy = self.knowledge_base.slot_policies.get(field.slot_code)
            if policy is not None:
                parts.extend([policy.display_name, *policy.aliases])
        seen: set[str] = set()
        ordered_parts: list[str] = []
        for part in parts:
            normalized = part.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            ordered_parts.append(normalized)
        return " ".join(ordered_parts)

    def _query_scope_hints(self, field: FormField) -> list[str]:
        raw_hints = field.metadata.get("query_scope_hints") if isinstance(field.metadata, dict) else None
        if not isinstance(raw_hints, list):
            return []
        deduped: list[str] = []
        seen: set[str] = set()
        for hint in raw_hints:
            normalized = str(hint).strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            deduped.append(normalized)
        return deduped

    def _apply_scope_prefixes(self, field: FormField, variants: list[str]) -> list[str]:
        scope_hints = self._query_scope_hints(field)
        if not scope_hints:
            return variants
        scoped_variants: list[str] = []
        for variant in variants:
            normalized_variant = normalize_phrase_query(variant)
            if not normalized_variant:
                continue
            if any(scope_hint in normalized_variant for scope_hint in scope_hints):
                scoped_variants.append(normalized_variant)
                continue
            for scope_hint in scope_hints[:2]:
                scoped_variants.append(normalize_phrase_query(f"{scope_hint} {normalized_variant}"))
            scoped_variants.append(normalized_variant)
        deduped: list[str] = []
        seen: set[str] = set()
        for variant in scoped_variants:
            if not variant or variant in seen:
                continue
            seen.add(variant)
            deduped.append(variant)
        return deduped

    def _build_rule_query_variants(self, field: FormField) -> list[str]:
        phrase_question = normalize_phrase_query(field.display_name)
        hints = self._query_hint_terms(field.display_name)
        row_context = [item.strip() for item in field.row_context if item.strip()]
        targeted_variants: list[str] = []
        question = field.display_name
        if "地址" in question:
            targeted_variants.append("机房地址 数据中心位置 详细地址 位于 地理位置")
        if "油库" in question or "油站" in question:
            targeted_variants.append("油库 油罐 供油协议 油站 长期供油")
        if "北向接口" in question:
            targeted_variants.append("北向接口 实时采集 接入动环系统 接入监控 实时传输")
        if "网络监控" in question:
            targeted_variants.append("网络监控 流量监控 丢包 时延 拨测")
        if "端口" in question and "限制" in question:
            targeted_variants.append("端口限制 备案资质 封堵 80 443 8080")
        if "入楼管井" in question:
            targeted_variants.append("网络拓扑 双路由 双V字形 两套骨干网设备 两套省网设备")
        if "巡检" in question and "频率" in question:
            targeted_variants.append("巡检 每日巡检 异常处理 重保服务")
        variants = [
            normalize_phrase_query(self._build_query_text(field, include_slot_terms=False)),
            " ".join(part for part in [phrase_question, *hints] if part),
            " ".join(part for part in [phrase_question, *row_context[:2]] if part),
            " ".join(part for part in [*row_context[:2], *hints] if part),
            " ".join(hints),
            *targeted_variants,
        ]
        seen: set[str] = set()
        deduped: list[str] = []
        for variant in variants:
            normalized = normalize_phrase_query(variant)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            deduped.append(normalized)
        return self._apply_scope_prefixes(field, deduped)

    def _build_query_variants(self, field: FormField) -> list[str]:
        fallback_variants = self._build_rule_query_variants(field)
        if self.query_planner is None:
            return fallback_variants
        plan = self.query_planner.build(field, fallback_variants=fallback_variants)
        if plan is None or not plan.query_variants:
            return fallback_variants
        return self._apply_scope_prefixes(field, plan.query_variants)

    def _retrieval_settings_for_field(self, field: FormField) -> tuple[RetrievalSettings, int, int]:
        base_section_k = getattr(self.settings.retrieval, "section_top_k", max(self.settings.retrieval.top_k, 3))
        base_block_k = getattr(self.settings.retrieval, "block_top_k", self.settings.retrieval.top_k)
        if self._is_complex_retrieval_field(field):
            section_top_k = base_section_k + 2
            block_top_k = base_block_k + 3
            per_query_block_k = max(block_top_k, base_block_k + 1)
        else:
            section_top_k = base_section_k + 1
            block_top_k = base_block_k + 1
            per_query_block_k = max(block_top_k, base_block_k)
        retrieval_settings = self.settings.retrieval.model_copy(
            update={
                "section_top_k": section_top_k,
                "block_top_k": block_top_k,
                "top_k": max(self.settings.retrieval.top_k, block_top_k),
            }
        )
        return retrieval_settings, per_query_block_k, block_top_k

    def _retrieve_blocks_v2(self, field: FormField):
        query_variants = self._build_query_variants(field)
        retrieval_settings, per_query_block_k, block_top_k = self._retrieval_settings_for_field(field)
        final_top_k = min(getattr(retrieval_settings, "final_rerank_top_k", 3), block_top_k)
        if len(query_variants) == 1:
            hits = self.knowledge_base.retrieve_blocks(query_variants[0], retrieval_settings)
            return self.knowledge_base.rerank_blocks(
                field.display_name,
                hits,
                top_k=final_top_k,
            )
        return self.knowledge_base.retrieve_blocks_multi(
            query_variants,
            retrieval_settings,
            per_query_block_k=per_query_block_k,
            neighbor_window=1,
            neighbor_limit=max(2, block_top_k // 2),
            final_rerank_query=field.display_name,
            final_top_k=final_top_k,
        )

    def _build_fill_run(self, template: FormTemplate, patches: list[FieldPatch]) -> FillRun:
        summary = {
            "auto_filled": sum(item.status == PatchStatus.AUTO_FILLED for item in patches),
            "review_required": sum(item.status == PatchStatus.REVIEW_REQUIRED for item in patches),
            "rejected": sum(item.status == PatchStatus.REJECTED for item in patches),
        }
        return FillRun(
            run_id=md5(f"{template.template_id}:{template.file_path}".encode("utf-8")).hexdigest()[:12],
            template_id=template.template_id,
            form_path=template.file_path,
            patches=patches,
            summary=summary,
        )

    def _preferred_short_answers(self, question: str) -> set[str]:
        yes_value, no_value = binary_labels(question)
        if yes_value is None or no_value is None:
            return set()
        return {yes_value, no_value}

    def _answer_needs_refinement(self, question: str, value: str) -> bool:
        normalized = value.strip()
        if not normalized:
            return True
        if question_requires_detailed_answer(question):
            return answer_is_short_binary(normalized) and normalized != "不涉及"
        if len(normalized) > 24 or " / " in normalized or "\n" in normalized:
            return True
        if question_requires_structured_value(question):
            if answer_is_short_binary(normalized) and normalized != "不涉及":
                return True
            separator_count = sum(normalized.count(token) for token in ("、", "，", ",", "；", ";"))
            if any(token in question for token in ("数量", "功率", "容量", "规格", "面积", "温湿度", "年限", "日期", "时间", "时长", "尺寸", "U位")):
                if separator_count >= 2:
                    return True
            elif separator_count >= 4:
                return True
            return False
        preferred_answers = self._preferred_short_answers(question)
        return bool(preferred_answers) and normalized not in preferred_answers

    def _should_try_llm_v2(
        self,
        field: FormField,
        direct_candidate: DirectAnswerCandidate | None,
    ) -> bool:
        if self.llm_answer_builder is None:
            return False
        if direct_candidate is None:
            return True
        if direct_candidate.confidence < self.settings.validation.auto_fill_min_confidence:
            return True
        return self._answer_needs_refinement(field.display_name, direct_candidate.value)

    def _should_try_mas_v2(
        self,
        field: FormField,
        direct_candidate: DirectAnswerCandidate | None,
    ) -> bool:
        if self.mas_answer_builder is None:
            return False
        if direct_candidate is None:
            return True
        if not self._is_complex_retrieval_field(field):
            return False
        question = field.display_name
        if (
            question_requires_structured_value(question)
            and not answer_is_short_binary(direct_candidate.value)
            and direct_candidate.confidence >= self.settings.validation.auto_fill_min_confidence - 0.08
        ):
            return False
        if (
            direct_candidate.confidence >= self.settings.validation.auto_fill_min_confidence
            and not self._answer_needs_refinement(question, direct_candidate.value)
        ):
            return False
        return True

    def _choose_v2_candidate(
        self,
        field: FormField,
        direct_candidate: DirectAnswerCandidate | None,
        llm_candidate: DirectAnswerCandidate | None,
    ) -> DirectAnswerCandidate | None:
        if direct_candidate is None:
            return llm_candidate
        if llm_candidate is None:
            return direct_candidate
        if direct_candidate.strategy == "paragraph_range_judgement" and llm_candidate.value != direct_candidate.value:
            return direct_candidate
        if llm_candidate.confidence >= direct_candidate.confidence + 0.03:
            return llm_candidate
        if llm_candidate.value == direct_candidate.value and llm_candidate.confidence >= direct_candidate.confidence:
            return llm_candidate
        direct_needs_refinement = self._answer_needs_refinement(field.display_name, direct_candidate.value)
        llm_needs_refinement = self._answer_needs_refinement(field.display_name, llm_candidate.value)
        if direct_needs_refinement and not llm_needs_refinement:
            if llm_candidate.confidence >= direct_candidate.confidence - 0.08:
                return llm_candidate
        return direct_candidate

    def _should_prefer_direct_over_mas(
        self,
        direct_candidate: DirectAnswerCandidate | None,
        mas_decision: MASAnswerDecision | None,
    ) -> bool:
        if direct_candidate is None or mas_decision is None:
            return False
        if direct_candidate.strategy == "paragraph_range_judgement" and mas_decision.answer != direct_candidate.value:
            return True
        if (
            mas_decision.abstain
            and direct_candidate.strategy == "paragraph_voltage_extract"
            and direct_candidate.confidence >= self.settings.validation.auto_fill_min_confidence - 0.08
        ):
            return True
        return False

    def _build_v2_evidences(
        self,
        hits,
        *,
        answer_strategy: str,
        mas_decision: MASAnswerDecision | None = None,
    ) -> list[dict]:
        evidences: list[dict] = []
        for hit in hits:
            evidence = self.knowledge_base.build_block_evidence(hit)
            metadata = dict(evidence.get("metadata") or {})
            metadata["answer_strategy"] = answer_strategy
            if mas_decision is not None:
                metadata["mas_abstain"] = mas_decision.abstain
                metadata["mas_answer_status"] = mas_decision.answer_status
                metadata["mas_reasoning_summary"] = mas_decision.reasoning_summary
                metadata["mas_missing_subquestions"] = list(mas_decision.missing_subquestions)
                metadata["mas_used_block_indices"] = list(mas_decision.used_block_indices)
                metadata["mas_subquestion_coverage"] = dict(mas_decision.subquestion_coverage)
            evidence["metadata"] = metadata
            evidences.append(evidence)
        return evidences

    def fill_template_v2(self, template: FormTemplate, context: FillContext | None = None) -> FillRun:
        context = context or FillContext()
        patches: list[FieldPatch] = []
        for field in template.fields:
            retrieved_blocks = self._retrieve_blocks_v2(field)
            block_evidences = [self.knowledge_base.build_block_evidence(hit) for hit in retrieved_blocks]
            direct_candidate = self.direct_answer_builder.build(field, retrieved_blocks)
            mas_context_hits = self.knowledge_base.build_section_context_hits(
                retrieved_blocks,
                top_section_k=min(3, max(1, len(retrieved_blocks))),
            )

            mas_decision = None
            if self.mas_answer_builder is not None:
                mas_decision = self.mas_answer_builder.build(
                    field,
                    mas_context_hits,
                    heuristic_candidate=direct_candidate,
                )
            if (
                mas_decision is not None
                and mas_decision.answer
                and not self.direct_answer_builder._is_forced_value_reasonable(  # noqa: SLF001
                    field.display_name,
                    mas_decision.answer,
                )
            ):
                mas_decision = MASAnswerDecision(
                    answer=None,
                    confidence=mas_decision.confidence,
                    abstain=True,
                    answer_status="none",
                    used_hits=mas_decision.used_hits,
                    used_block_indices=mas_decision.used_block_indices,
                    missing_subquestions=mas_decision.missing_subquestions,
                    reasoning_summary=mas_decision.reasoning_summary,
                    review_reason=mas_decision.review_reason or "MAS answer is not writable as a field value.",
                    subquestion_coverage=mas_decision.subquestion_coverage,
                    strategy=f"{mas_decision.strategy}_invalid_value_filtered",
                )
            if self._should_prefer_direct_over_mas(direct_candidate, mas_decision):
                mas_decision = None
            if mas_decision is not None:
                mas_hits = mas_decision.used_hits or retrieved_blocks[: min(len(retrieved_blocks), 3)]
                mas_evidences = self._build_v2_evidences(
                    mas_hits,
                    answer_strategy=mas_decision.strategy,
                    mas_decision=mas_decision,
                )
                if mas_decision.answer_status == "partial" and mas_decision.answer:
                    patches.append(
                        FieldPatch(
                            field_id=field.field_id,
                            sheet_name=field.sheet_name,
                            cell_coordinate=field.cell_coordinate,
                            value=mas_decision.answer,
                            confidence=min(
                                mas_decision.confidence,
                                self.settings.validation.auto_fill_min_confidence - 0.01,
                            ),
                            source_evidence=mas_evidences or block_evidences,
                            status=PatchStatus.REVIEW_REQUIRED,
                            review_reason=(
                                mas_decision.review_reason
                                or "MAS found a usable partial answer, but some subquestions still require review."
                            ),
                        )
                    )
                    continue
                if mas_decision.abstain or mas_decision.answer is None or mas_decision.answer_status == "none":
                    review_candidate = self.direct_answer_builder.build_review_candidate(field, retrieved_blocks)
                    if review_candidate is None:
                        review_candidate = self.direct_answer_builder.build_review_candidate(field, mas_context_hits)
                    if (
                        review_candidate is not None
                        and not self.direct_answer_builder._is_forced_value_reasonable(  # noqa: SLF001
                            field.display_name,
                            review_candidate.value,
                        )
                    ):
                        review_candidate = None
                    if review_candidate is None:
                        review_candidate = self.direct_answer_builder.build_forced_review_candidate(
                            field,
                            mas_context_hits or retrieved_blocks,
                        )
                    if review_candidate is None:
                        review_candidate = self.direct_answer_builder.build_placeholder_review_candidate(
                            field,
                            mas_context_hits or retrieved_blocks,
                        )
                    if review_candidate is not None:
                        patches.append(
                            FieldPatch(
                                field_id=field.field_id,
                                sheet_name=field.sheet_name,
                                cell_coordinate=field.cell_coordinate,
                                value=review_candidate.value,
                                confidence=min(
                                    review_candidate.confidence,
                                    self.settings.validation.auto_fill_min_confidence - 0.01,
                                ),
                                source_evidence=mas_evidences or block_evidences,
                                status=PatchStatus.REVIEW_REQUIRED,
                                review_reason=(
                                    mas_decision.review_reason
                                    or (
                                        "No direct block answer found."
                                        if retrieved_blocks
                                        else "No relevant block found."
                                    )
                                ),
                            )
                        )
                        continue
                    patches.append(
                        FieldPatch(
                            field_id=field.field_id,
                            sheet_name=field.sheet_name,
                            cell_coordinate=field.cell_coordinate,
                            confidence=mas_decision.confidence,
                            source_evidence=mas_evidences or block_evidences,
                            status=PatchStatus.REVIEW_REQUIRED,
                            review_reason=(
                                mas_decision.review_reason
                                or (
                                    "No direct block answer found."
                                    if retrieved_blocks
                                    else "No relevant block found."
                                )
                            ),
                        )
                    )
                    continue

                needs_refinement = self._answer_needs_refinement(field.display_name, mas_decision.answer)
                status = (
                    PatchStatus.AUTO_FILLED
                    if mas_decision.confidence >= self.settings.validation.auto_fill_min_confidence and not needs_refinement
                    else PatchStatus.REVIEW_REQUIRED
                )
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        status=status,
                        value=mas_decision.answer,
                        confidence=mas_decision.confidence,
                        source_evidence=mas_evidences or block_evidences,
                        review_reason=None
                        if status == PatchStatus.AUTO_FILLED
                        else (
                            mas_decision.review_reason
                            or (
                                "Answer style is incomplete for this field and requires review."
                                if needs_refinement
                                else "MAS answer confidence is below auto-fill threshold."
                            )
                        ),
                    )
                )
                continue

            chosen_candidate = direct_candidate
            if (
                chosen_candidate is not None
                and not self.direct_answer_builder._is_forced_value_reasonable(  # noqa: SLF001
                    field.display_name,
                    chosen_candidate.value,
                )
            ):
                chosen_candidate = None
            if chosen_candidate is None:
                chosen_candidate = self.direct_answer_builder.build_forced_review_candidate(field, retrieved_blocks)
            if chosen_candidate is None:
                chosen_candidate = self.direct_answer_builder.build_placeholder_review_candidate(field, retrieved_blocks)
            if chosen_candidate is None:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        value="待人工确认",
                        confidence=retrieved_blocks[0].score if retrieved_blocks else 0.0,
                        source_evidence=block_evidences,
                        status=PatchStatus.REVIEW_REQUIRED,
                        review_reason=(
                            "No direct block answer found."
                            if retrieved_blocks
                            else "No relevant block found."
                        ),
                    )
                )
                continue

            evidences = self._build_v2_evidences([chosen_candidate.primary_hit], answer_strategy=chosen_candidate.strategy)
            needs_refinement = self._answer_needs_refinement(field.display_name, chosen_candidate.value)
            status = (
                PatchStatus.AUTO_FILLED
                if chosen_candidate.confidence >= self.settings.validation.auto_fill_min_confidence and not needs_refinement
                else PatchStatus.REVIEW_REQUIRED
            )
            patches.append(
                FieldPatch(
                    field_id=field.field_id,
                    sheet_name=field.sheet_name,
                    cell_coordinate=field.cell_coordinate,
                    status=status,
                    value=chosen_candidate.value,
                    confidence=chosen_candidate.confidence,
                    source_evidence=evidences,
                    review_reason=None
                    if status == PatchStatus.AUTO_FILLED
                    else (
                        "Answer style is incomplete for this field and requires review."
                        if needs_refinement
                        else "Direct block answer confidence is below auto-fill threshold."
                    ),
                )
            )

        return self._build_fill_run(template, patches)

    def fill_template(self, template: FormTemplate, context: FillContext | None = None) -> FillRun:
        context = context or FillContext()
        patches: list[FieldPatch] = []
        for field in template.fields:
            query_text = self._build_query_text(field)
            retrieved_blocks = self.knowledge_base.retrieve_blocks(query_text, self.settings.retrieval)
            block_evidences = [self.knowledge_base.build_block_evidence(hit) for hit in retrieved_blocks]

            if not field.slot_code:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        confidence=retrieved_blocks[0].score if retrieved_blocks else 0.0,
                        source_evidence=block_evidences,
                        status=PatchStatus.REVIEW_REQUIRED,
                        review_reason=(
                            "Unable to map field to slot."
                            if not retrieved_blocks
                            else "Retrieved evidence but field is not mapped to a slot."
                        ),
                    )
                )
                continue

            policy = self.knowledge_base.slot_policies.get(field.slot_code)
            if policy is None:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        slot_code=field.slot_code,
                        confidence=retrieved_blocks[0].score if retrieved_blocks else 0.0,
                        source_evidence=block_evidences,
                        status=PatchStatus.REVIEW_REQUIRED,
                        review_reason="Slot policy is missing.",
                    )
                )
                continue

            if policy.auto_fill_strategy in {"manual_only", "schema-only"}:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        slot_code=field.slot_code,
                        confidence=retrieved_blocks[0].score if retrieved_blocks else 0.0,
                        source_evidence=block_evidences,
                        status=PatchStatus.REVIEW_REQUIRED,
                        review_reason="Slot is configured as manual-only.",
                    )
                )
                continue

            candidates = self.knowledge_base.retrieve_facts_from_blocks(
                slot_code=field.slot_code,
                query=query_text,
                entity_id=context.entity_id,
                retrieval_settings=self.settings.retrieval,
                block_hits=retrieved_blocks,
            )
            if not candidates:
                candidates = self.knowledge_base.retrieve_facts(
                    slot_code=field.slot_code,
                    query=query_text,
                    entity_id=context.entity_id,
                    retrieval_settings=self.settings.retrieval,
                )
            if not candidates:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        slot_code=field.slot_code,
                        confidence=retrieved_blocks[0].score if retrieved_blocks else 0.0,
                        source_evidence=block_evidences,
                        status=PatchStatus.REVIEW_REQUIRED,
                        review_reason="No candidate fact found.",
                    )
                )
                continue

            chosen = candidates[0]
            candidate_value = (
                chosen.fact.normalized_value
                if chosen.fact.normalized_value is not None
                else chosen.fact.value
            )
            formatted_value = self.validator.format_value(field.slot_code, candidate_value)
            validation = self.validator.validate(field.slot_code, candidate_value)
            if not validation.is_valid:
                patches.append(
                    FieldPatch(
                        field_id=field.field_id,
                        sheet_name=field.sheet_name,
                        cell_coordinate=field.cell_coordinate,
                        slot_code=field.slot_code,
                        status=PatchStatus.REJECTED,
                        value=formatted_value,
                        confidence=chosen.score,
                        review_reason="; ".join(issue.message for issue in validation.issues),
                    )
                )
                continue

            status = (
                PatchStatus.AUTO_FILLED
                if (
                    chosen.score >= self.settings.validation.auto_fill_min_confidence
                    and field.mapping_confidence >= self.settings.validation.mapper_min_confidence
                )
                else PatchStatus.REVIEW_REQUIRED
            )
            block_hits_by_id = {hit.record.block_id: hit for hit in retrieved_blocks}
            evidences = [
                self.knowledge_base.evidences[evidence_id].model_dump()
                for evidence_id in chosen.fact.evidence_ids
                if evidence_id in self.knowledge_base.evidences
            ]
            for evidence in evidences:
                block_id = evidence.get("block_id")
                hit = block_hits_by_id.get(block_id)
                if hit is None:
                    continue
                metadata = dict(evidence.get("metadata") or {})
                metadata.update(
                    {
                        "retrieval_score": hit.score,
                        "block_score": hit.block_score,
                        "section_score": hit.section_score,
                        "rerank_score": hit.rerank_score,
                    }
                )
                evidence["metadata"] = metadata
            if not evidences:
                evidences = block_evidences
            patches.append(
                FieldPatch(
                    field_id=field.field_id,
                    sheet_name=field.sheet_name,
                    cell_coordinate=field.cell_coordinate,
                    slot_code=field.slot_code,
                    status=status,
                    value=formatted_value,
                    confidence=chosen.score,
                    source_evidence=evidences,
                    review_reason=None
                    if status == PatchStatus.AUTO_FILLED
                    else (
                        "Field-to-slot mapping confidence is below auto-fill threshold."
                        if field.mapping_confidence < self.settings.validation.mapper_min_confidence
                        else "Candidate found but confidence is below auto-fill threshold."
                    ),
                )
            )

        return self._build_fill_run(template, patches)
