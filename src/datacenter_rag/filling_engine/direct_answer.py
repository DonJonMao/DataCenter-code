from __future__ import annotations

import re
from dataclasses import dataclass

from datacenter_rag.document_ir.models import BlockType
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.retrieval.models import RetrievedBlock
from datacenter_rag.utils.text import normalize_text, similarity

_A1_COORDINATE_RE = re.compile(r"^(?P<col>[A-Za-z]+)(?P<row>\d+)$")
_R1C1_COORDINATE_RE = re.compile(r"^R\d+C(?P<col>\d+)$", re.IGNORECASE)
_RANGE_RE = re.compile(
    r"(?P<low>\d+(?:\.\d+)?)\s*(?P<unit>℃|°C|°|%|％)?\s*[～\-~至到]\s*(?P<high>\d+(?:\.\d+)?)\s*(?P<unit2>℃|°C|°|%|％)?",
    re.IGNORECASE,
)
_SHORT_BINARY_ANSWERS = {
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
}
_NOT_APPLICABLE_TOKENS = ("不涉及", "不适用", "暂不涉及")
_HEADER_LIKE_TERMS = (
    "序号",
    "条目",
    "能力描述",
    "是否满足",
    "具体数值",
    "证明材料",
    "应答",
    "答案",
    "sheet",
)
_MATERIAL_LIKE_TERMS = (
    "证明材料",
    "证明文件",
    "附件",
    "照片",
    "图片",
    "截图",
)
_DETAIL_QUESTION_TOKENS = (
    "注明",
    "如果有",
    "是否收费",
    "收费",
    "记录",
    "周期",
    "端口限制",
    "比如",
    "扩容",
)
_STRUCTURED_VALUE_TOKENS = (
    "名称",
    "地址",
    "型号",
    "品牌",
    "容量",
    "功率",
    "数量",
    "规格",
    "面积",
    "温湿度",
    "年限",
    "日期",
    "时间",
    "时长",
    "大小",
    "尺寸",
    "模式",
    "方式",
    "架构",
    "接入",
    "配置",
    "类型",
    "来源",
    "电源",
    "声明",
    "登记",
    "计划",
    "记录",
    "环境",
)
_NUMERIC_VALUE_TOKENS = (
    "容量",
    "功率",
    "数量",
    "规格",
    "面积",
    "温湿度",
    "年限",
    "日期",
    "时间",
    "时长",
    "大小",
    "尺寸",
    "U位",
)
_SUBJECT_BOUND_VALUE_TOKENS = (
    "品牌",
    "型号",
    "容量",
    "功率",
    "规格",
    "模式",
    "方式",
    "配置",
    "类型",
    "来源",
    "电源",
    "接入",
)
_VALUE_SUFFIX_TOKENS = tuple(sorted(_STRUCTURED_VALUE_TOKENS, key=len, reverse=True))
_POSITIVE_TOKENS = ("具备", "满足", "支持", "开放", "可以", "有", "是", "符合", "采用", "配置", "存在")
_NEGATIVE_TOKENS = ("不具备", "不存在", "不满足", "不提供", "无", "否", "未", "不可", "不可以")
_ADDRESS_TOKENS = ("省", "市", "区", "县", "路", "大道", "街", "号", "位于")
_META_UNCERTAINTY_TOKENS = ("证据", "未提及", "未覆盖", "缺失", "无法", "不能", "说明", "验证", "找到", "推导")


def binary_labels(question: str) -> tuple[str | None, str | None]:
    if "是否存在" in question:
        return "存在", "不存在"
    if "是否可以" in question:
        return "可以", "不可以"
    if "是否有" in question or "有无" in question:
        return "有", "无"
    if any(token in question for token in ("是否满足", "是否符合", "是否达到")):
        return "满足要求", "不满足要求"
    if "是否" in question:
        return "是", "否"
    return None, None


def _compress_binary_text(answer: str, *, yes_value: str, no_value: str) -> str | None:
    normalized = answer.strip().lower()
    if any(token in normalized for token in _META_UNCERTAINTY_TOKENS):
        return None
    if any(token in normalized for token in _NEGATIVE_TOKENS):
        return no_value
    if any(token in normalized for token in _POSITIVE_TOKENS):
        return yes_value
    return None


def answer_is_short_binary(answer: str) -> bool:
    return answer.strip() in _SHORT_BINARY_ANSWERS


def question_requires_detailed_answer(question: str) -> bool:
    return any(token in question for token in _DETAIL_QUESTION_TOKENS)


def question_requires_structured_value(question: str) -> bool:
    if binary_labels(question) != (None, None):
        return False
    return any(token in question for token in _STRUCTURED_VALUE_TOKENS)


def question_prefers_requirement_label(question: str) -> bool:
    if question_requires_detailed_answer(question):
        return False
    if question_requires_structured_value(question):
        return False
    if any(token in question for token in ("地址", "端口", "运营商", "北向接口", "收费", "周期", "巡检", "扩容")):
        return False
    if binary_labels(question) != (None, None):
        return True
    return any(
        token in question
        for token in (
            "应",
            "不应",
            "需要",
            "配置",
            "具备",
            "维持",
            "设置",
            "处于",
            "标准",
            "技术要求",
        )
    )


def canonicalize_answer_for_question(question: str, answer: str, *, supporting_text: str = "") -> str:
    normalized = answer.strip()
    if not normalized:
        return normalized
    if question_requires_structured_value(question):
        stripped = _strip_binary_prefix_for_structured_value(normalized)
        if stripped:
            return stripped
        return normalized
    combined = " ".join(part for part in (normalized, supporting_text.strip()) if part).lower()
    yes_value, no_value = binary_labels(question)
    if yes_value is not None and no_value is not None:
        compressed = _compress_binary_text(combined, yes_value=yes_value, no_value=no_value)
        if compressed is not None:
            return compressed
    if question_prefers_requirement_label(question):
        if any(token in combined for token in _META_UNCERTAINTY_TOKENS):
            return normalized
        if any(token in combined for token in _NEGATIVE_TOKENS):
            return "不满足要求"
        if any(token in combined for token in _POSITIVE_TOKENS):
            return "满足要求"
        if any(token in normalized for token in ("≥", "≤", ">=", "<=", "不小于", "不大于")):
            return "满足要求"
    return normalized


def question_allows_not_applicable(question: str) -> bool:
    return any(token in question for token in ("运营商", "接入", "端口", "备案", "收费", "增值"))


def _is_header_like_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return False
    if normalized in _HEADER_LIKE_TERMS:
        return True
    return sum(term in normalized for term in _HEADER_LIKE_TERMS) >= 2


def _is_material_like_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return False
    return any(term in normalized for term in _MATERIAL_LIKE_TERMS)


def answer_is_compatible(question: str, answer: str, supporting_text: str) -> bool:
    normalized_answer = normalize_text(answer)
    normalized_support = normalize_text(supporting_text)
    combined = " ".join(part for part in (normalized_answer, normalized_support) if part)
    if not normalized_answer or not combined:
        return False
    if _is_header_like_text(answer) or _is_material_like_text(answer):
        return False
    if question_requires_detailed_answer(question) and answer_is_short_binary(answer):
        return answer.strip() == "不涉及"
    if question_requires_structured_value(question):
        stripped_answer = _strip_binary_prefix_for_structured_value(answer)
        normalized_stripped = normalize_text(stripped_answer)
        if not stripped_answer or answer_is_short_binary(stripped_answer):
            return False
        if any(token in question for token in _NUMERIC_VALUE_TOKENS):
            return _contains_numeric_signal(normalized_stripped) or _contains_numeric_signal(normalized_support)
        if any(token in question for token in _SUBJECT_BOUND_VALUE_TOKENS):
            subject_tokens = _extract_subject_tokens(question)
            if subject_tokens and not any(token in combined for token in subject_tokens):
                return False
    if any(token in combined for token in _NOT_APPLICABLE_TOKENS):
        return question_allows_not_applicable(question)
    if "名称" in question and "地址" not in question:
        if any(token in normalized_answer for token in ("路", "大道", "街", "区", "位于")):
            return False
        return any(token in combined for token in ("数据中心", "机房", "号楼", "楼"))
    if "地址" in question:
        if any(token in combined for token in ("电话", "邮箱", "@", "联系人", "值班室")):
            return False
        return any(token in combined for token in _ADDRESS_TOKENS)
    if "等保" in question:
        return any(token in combined for token in ("等保", "等级保护", "二级", "三级", "2级", "3级"))
    if "产权证明" in question or "租期" in question:
        return any(token in combined for token in ("产权", "租期", "租赁", "证明"))
    if "备案" in question and "文件" in question:
        return any(token in combined for token in ("备案", "审批", "立项"))
    if "精密空调" in question:
        if any(token in combined for token in ("无精密空调", "未配置精密空调", "未采用精密空调", "未配置此类空调")):
            return True
        return "精密空调" in combined and any(token in combined for token in ("制冷", "设计", "整通道", "整房间", "冷量"))
    if "柴油发电机" in question and any(token in normalize_text(question) for token in ("10kv", "400v", "中压", "低压")):
        return "柴油发电机" in combined and any(token in combined for token in ("10kv", "400v", "中压", "低压"))
    if "空载" in question or "带载" in question:
        return "柴油发电机" in combined and any(token in combined for token in ("空载", "带载")) and any(
            token in combined for token in ("月", "季度", "周", "天", "年")
        )
    if "冷冻水" in question and "冷却水" in question:
        return any(token in combined for token in ("冷冻水", "冷却水")) and any(
            token in combined for token in ("环形", "双阀", "单阀", "支管", "冗余")
        )
    if "可用性" in question or "不可用时间" in question:
        return any(token in combined for token in ("可用性", "99.99", "分钟", "不可用"))
    if "扩容" in question:
        return any(token in combined for token in ("扩容", "周期"))
    if "运营商" in question:
        return ("运营商" in combined) or ("接入" in combined) or ("不涉及" in combined) or ("骨干" in combined and "接入" in combined)
    if "入楼管井" in question:
        return any(token in combined for token in ("入楼", "管井", "路由", "方向", "运营商", "接入"))
    if "带宽" in question and "共享" in question:
        return ("不存在" in combined) or ("带宽" in combined and "共享" in combined)
    if "ddos" in normalize_text(question):
        if not any(token in combined for token in ("ddos", "攻击", "清洗", "防护")):
            return False
        if "收费" in question or "付费" in question:
            return any(token in combined for token in ("收费", "付费", "增值", "订购"))
        return True
    if "端口" in question:
        return any(token in combined for token in ("80", "443", "8080", "备案", "封堵", "限制"))
    if "网络监控" in question:
        if "端口类型" in combined and not any(token in combined for token in ("流量", "丢包", "时延", "拨测", "监控")):
            return False
        return any(token in combined for token in ("流量", "丢包", "时延", "拨测", "监控", "跳数"))
    if "北向接口" in question:
        return any(token in combined for token in ("北向接口", "接口开放", "开放接口", "对接", "接入")) or (
            "实时" in combined and "传输" in combined
        )
    if "入楼管井" in question:
        return any(token in combined for token in ("双路由", "双v字", "上联", "骨干网", "省网")) and not any(
            token in combined for token in ("供水", "补水", "冷却", "制冷")
        )
    if "巡检" in question and "整改" in question:
        return "巡检" in combined and "整改" in combined
    if "周报" in question and "月报" in question:
        return "周报" in combined and "月报" in combined
    if "布线" in question and "上架周期" in question:
        return any(token in combined for token in ("周期", "自然日", "工作日", "天"))
    if "10kv" in normalize_text(question) and any(token in question for token in ("变电站", "市电", "载荷", "负载")):
        return any(token in combined for token in ("10kv", "市电")) and any(
            token in combined for token in ("两路", "双路", "2路")
        )
    return True


def _strip_binary_prefix_for_structured_value(answer: str) -> str:
    normalized = answer.strip()
    if not normalized:
        return normalized
    slash_parts = [part.strip() for part in re.split(r"\s*/\s*", normalized) if part.strip()]
    if len(slash_parts) >= 2 and slash_parts[0] in _SHORT_BINARY_ANSWERS:
        return " / ".join(slash_parts[1:])
    prefix_patterns = (
        "是，",
        "是,",
        "是：",
        "是:",
        "是 ",
        "满足，",
        "满足,",
        "满足：",
        "满足:",
        "满足 ",
        "满足要求，",
        "满足要求,",
        "满足要求：",
        "满足要求:",
        "满足要求 ",
    )
    for pattern in prefix_patterns:
        if normalized.startswith(pattern):
            stripped = normalized[len(pattern) :].strip()
            if stripped:
                return stripped
    return normalized


def _contains_numeric_signal(text: str) -> bool:
    if not text:
        return False
    if any(char.isdigit() for char in text):
        return True
    unit_patterns = (
        r"\bkw\b",
        r"\bkva\b",
        r"㎡",
        r"m²",
        r"\bpa\b",
        r"%",
        r"℃",
        r"小时",
        r"分钟",
        r"年",
        r"月",
        r"日",
        r"天",
        r"\b[a-z]*\d+\s*[uU]\b",
    )
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in unit_patterns)


def _extract_subject_tokens(question: str) -> list[str]:
    subject = question
    if "/" in subject:
        subject = subject.split("/")[-1].strip()
    subject = re.sub(r"[（(].*?[)）]", " ", subject)
    for prefix in ("是否", "有无"):
        if subject.startswith(prefix):
            subject = subject[len(prefix) :].strip()
    for suffix in _VALUE_SUFFIX_TOKENS:
        if subject.endswith(suffix):
            subject = subject[: -len(suffix)].strip()
            break
    tokens: list[str] = []
    for item in re.split(r"[\s/、，,；：:\-]+", subject):
        normalized = normalize_text(item)
        if not normalized:
            continue
        if len(normalized) >= 2 or re.search(r"[a-zA-Z0-9]", normalized):
            if normalized not in tokens:
                tokens.append(normalized)
    return tokens


@dataclass
class DirectAnswerCandidate:
    value: str
    confidence: float
    primary_hit: RetrievedBlock
    strategy: str


class DirectAnswerBuilder:
    def build(self, field: FormField, block_hits: list[RetrievedBlock]) -> DirectAnswerCandidate | None:
        candidates: list[DirectAnswerCandidate] = []
        for hit in block_hits:
            table_candidate = self._build_from_table_row(field, hit)
            if table_candidate is not None:
                candidates.append(table_candidate)
            text_candidate = self._build_from_block_text(field, hit)
            if text_candidate is not None:
                candidates.append(text_candidate)
        if not candidates:
            return None
        candidates.sort(key=lambda item: item.confidence, reverse=True)
        return candidates[0]

    def build_review_candidate(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> DirectAnswerCandidate | None:
        review_candidate = self._build_from_review_patterns(field, block_hits)
        direct_candidate = self.build(field, block_hits)
        if question_requires_structured_value(field.display_name):
            if direct_candidate is not None and not answer_is_short_binary(direct_candidate.value):
                return direct_candidate
            if review_candidate is not None and answer_is_short_binary(review_candidate.value):
                return direct_candidate
        if review_candidate is None:
            return direct_candidate
        if direct_candidate is None:
            return review_candidate
        if answer_is_short_binary(review_candidate.value) and not answer_is_short_binary(direct_candidate.value):
            if review_candidate.confidence >= direct_candidate.confidence - 0.06:
                return review_candidate
        if review_candidate.confidence >= direct_candidate.confidence + 0.03:
            return review_candidate
        return direct_candidate

    def build_forced_review_candidate(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> DirectAnswerCandidate | None:
        review_candidate = self.build_review_candidate(field, block_hits)
        if review_candidate is not None:
            if not self._is_forced_value_reasonable(field.display_name, review_candidate.value):
                review_candidate = None
        if review_candidate is not None:
            return DirectAnswerCandidate(
                value=review_candidate.value,
                confidence=min(review_candidate.confidence, 0.59),
                primary_hit=review_candidate.primary_hit,
                strategy=f"{review_candidate.strategy}_forced_review",
            )
        if not block_hits:
            return None

        question = field.display_name
        combined_text = " ".join(hit.record.text.strip() for hit in block_hits[:5] if hit.record.text.strip())
        primary_hit = block_hits[0]
        evidence_score = max((hit.score for hit in block_hits[:5]), default=0.0)

        def candidate(value: str, strategy: str, *, confidence_bonus: float = 0.0) -> DirectAnswerCandidate:
            confidence = min(0.59, 0.30 + evidence_score * 0.24 + confidence_bonus)
            return DirectAnswerCandidate(
                value=value,
                confidence=confidence,
                primary_hit=primary_hit,
                strategy=strategy,
            )

        if "地址" in question:
            address_value = self._extract_address(combined_text)
            if address_value is not None and self._is_forced_value_reasonable(question, address_value):
                return candidate(address_value, "forced_address_review", confidence_bonus=0.10)

        if any(token in question for token in ("名称", "机房名", "数据中心名")):
            name_value = self._extract_name_from_hits(field, block_hits)
            if name_value is not None and self._is_forced_value_reasonable(question, name_value):
                return candidate(name_value, "forced_name_review", confidence_bonus=0.08)

        yes_value, no_value = binary_labels(question)
        if yes_value is not None and no_value is not None:
            compressed = self._compress_binary_answer(combined_text, yes_value=yes_value, no_value=no_value)
            if compressed is not None:
                return candidate(compressed, "forced_binary_review", confidence_bonus=0.04)

        if question_requires_detailed_answer(question):
            detail_value = self._extract_concise_detail_snippet(question, combined_text)
            if detail_value is not None and self._is_forced_value_reasonable(question, detail_value):
                return candidate(detail_value, "forced_detail_review")

        if question_requires_structured_value(question):
            structured_value = self._extract_structured_snippet(question, combined_text)
            if structured_value is not None and self._is_forced_value_reasonable(question, structured_value):
                return candidate(structured_value, "forced_structured_review")

        generic_value = self._extract_generic_forced_value(field, block_hits)
        if generic_value is not None and self._is_forced_value_reasonable(question, generic_value):
            return candidate(generic_value, "forced_generic_review")

        return None

    def build_placeholder_review_candidate(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> DirectAnswerCandidate | None:
        primary_hit = block_hits[0] if block_hits else None
        if primary_hit is None:
            return None
        return DirectAnswerCandidate(
            value=self._review_placeholder(field.display_name),
            confidence=0.20,
            primary_hit=primary_hit,
            strategy="forced_placeholder_review",
        )

    def _build_from_table_row(
        self,
        field: FormField,
        hit: RetrievedBlock,
    ) -> DirectAnswerCandidate | None:
        if hit.record.block_type != BlockType.TABLE_ROW:
            return None
        if self._should_skip_table_row(hit):
            return None
        cells = self._ordered_cells(hit.record.metadata.get("cells"))
        if len(cells) < 2:
            return None

        query_variants = [field.display_name, *field.row_context]
        category_column_index = hit.record.metadata.get("category_column_index")
        try:
            category_column_index = int(category_column_index) if category_column_index is not None else None
        except (TypeError, ValueError):
            category_column_index = None
        best_index = -1
        best_score = 0.0
        for index, (_coordinate, column_index, value) in enumerate(cells):
            if value.isdigit() or len(value.strip()) <= 1:
                continue
            if category_column_index is not None and column_index == category_column_index:
                continue
            score = max(similarity(query, value) for query in query_variants)
            if score > best_score:
                best_index = index
                best_score = score

        if best_index < 0:
            return None
        if hit.score < 0.15 and best_score < 0.20:
            return None
        if question_requires_structured_value(field.display_name) and best_score < 0.25:
            return None

        matched_column = cells[best_index][1]
        answer_values = [
            value
            for _coordinate, column_index, value in cells
            if column_index > matched_column and value.strip()
        ]
        if not answer_values:
            return None
        if question_requires_structured_value(field.display_name) and len(answer_values) >= 2:
            leading_value = answer_values[0].strip()
            if leading_value in _SHORT_BINARY_ANSWERS:
                answer_values = answer_values[1:]
        if not answer_values:
            return None

        if best_index < len(cells) - 2 and best_score < 0.20:
            return None

        raw_answer = " / ".join(answer_values)
        value = self._post_process_answer(field.display_name, raw_answer, supporting_text=hit.record.text)
        if not value or not answer_is_compatible(field.display_name, value, hit.record.text):
            return None

        confidence = min(1.0, 0.20 + best_score * 0.60 + hit.score * 0.40)
        if answer_is_short_binary(value):
            confidence = min(1.0, confidence + 0.12)
        return DirectAnswerCandidate(
            value=value,
            confidence=confidence,
            primary_hit=hit,
            strategy="table_row_direct",
        )

    def _build_from_block_text(
        self,
        field: FormField,
        hit: RetrievedBlock,
    ) -> DirectAnswerCandidate | None:
        text = hit.record.text.strip()
        if not text or hit.score < 0.03:
            return None

        question = field.display_name

        if "柴油发电机" in question and "几台" in question:
            count_match = re.search(r"(?P<count>\d+)\s*台[^\n。；]*柴油发电机", text, re.IGNORECASE)
            if count_match:
                return DirectAnswerCandidate(
                    value=f"{count_match.group('count')}台",
                    confidence=min(1.0, 0.28 + hit.score * 0.55),
                    primary_hit=hit,
                    strategy="paragraph_count_extract",
                )

        if "柴油发电机" in question and ("中压" in question or "低压" in question or "10KV" in question or "400V" in question):
            voltage_value = self._extract_generator_voltage(question, text, supporting_text=text)
            if voltage_value is not None and answer_is_compatible(question, voltage_value, text):
                return DirectAnswerCandidate(
                    value=voltage_value,
                    confidence=min(1.0, 0.32 + hit.score * 0.55),
                    primary_hit=hit,
                    strategy="paragraph_voltage_extract",
                )

        periodic_value = self._extract_generator_test_cycle(question, text, supporting_text=text)
        if periodic_value is not None and answer_is_compatible(question, periodic_value, text):
            return DirectAnswerCandidate(
                value=periodic_value,
                confidence=min(1.0, 0.26 + hit.score * 0.50),
                primary_hit=hit,
                strategy="paragraph_periodic_extract",
            )

        range_value = self._answer_from_ranges(question, text)
        if range_value:
            return DirectAnswerCandidate(
                value=range_value,
                confidence=min(1.0, 0.26 + hit.score * 0.50),
                primary_hit=hit,
                strategy="paragraph_range_judgement",
            )

        if "双路供电" in question and any(token in text for token in ("双路供电", "两路", "a路供电", "b路供电")):
            return DirectAnswerCandidate(
                value="是" if "是否" in question else "满足要求",
                confidence=min(1.0, 0.22 + hit.score * 0.45),
                primary_hit=hit,
                strategy="paragraph_requirement_judgement",
            )

        if "动环监控" in question and "动环监控" in text:
            return DirectAnswerCandidate(
                value="有",
                confidence=min(1.0, 0.22 + hit.score * 0.45),
                primary_hit=hit,
                strategy="paragraph_keyword_judgement",
            )

        if "地址" in question:
            address_value = self._extract_address(text)
            if address_value is not None and answer_is_compatible(question, address_value, text):
                return DirectAnswerCandidate(
                    value=address_value,
                    confidence=min(1.0, 0.28 + hit.score * 0.50),
                    primary_hit=hit,
                    strategy="paragraph_address_extract",
                )

        if question_requires_detailed_answer(question):
            detail_value = self._post_process_answer(question, text, supporting_text=text)
            if detail_value and answer_is_compatible(question, detail_value, text):
                return DirectAnswerCandidate(
                    value=detail_value,
                    confidence=min(1.0, 0.20 + hit.score * 0.45),
                    primary_hit=hit,
                    strategy="paragraph_detail_extract",
                )

        return None

    def _post_process_answer(self, question: str, answer: str, *, supporting_text: str) -> str | None:
        answer = answer.strip()
        if not answer:
            return None

        if self._contains_not_applicable(answer, supporting_text):
            return "不涉及"

        absent_precision_air = self._extract_precision_air_conditioning_absence(question, answer, supporting_text)
        if absent_precision_air is not None:
            return absent_precision_air

        voltage_value = self._extract_generator_voltage(question, answer, supporting_text=supporting_text)
        if voltage_value is not None:
            return voltage_value

        periodic_value = self._extract_generator_test_cycle(question, answer, supporting_text=supporting_text)
        if periodic_value is not None:
            return periodic_value

        range_value = self._answer_from_ranges(question, answer) or self._answer_from_ranges(question, supporting_text)
        if range_value:
            return range_value

        combined_text = f"{answer} {supporting_text}"
        if "冷却塔补水" in question and any(token in combined_text for token in ("双路供水", "自备井", "快速补水", "补水泵")):
            return "满足要求"
        if "动环监控系统" in question and any(
            token in combined_text for token in ("接入动环系统", "动环实时采集", "已接入", "接入监控")
        ):
            return "有"
        if "北向接口" in question and any(
            token in combined_text for token in ("实时采集", "接入动环系统", "接入监控", "已接入")
        ):
            return "是"
        if "入楼管井" in question and any(
            token in combined_text for token in ("双V字", "双跨双V字", "双路由", "两套", "骨干网设备", "省网设备")
        ):
            return "移动IDC机房出口满足双路由"
        if "恒湿设备" in question and "新风系统" in question and any(
            token in combined_text for token in ("新风系统", "新风", "恒湿机", "恒湿")
        ):
            return "是"

        yes_value, no_value = binary_labels(question)
        if question_requires_detailed_answer(question):
            return answer[:96].strip()
        if question_requires_structured_value(question):
            stripped = _strip_binary_prefix_for_structured_value(answer)
            return stripped[:96].strip() if stripped else None

        if yes_value is not None and no_value is not None:
            compressed = self._compress_binary_answer(answer, yes_value=yes_value, no_value=no_value)
            if compressed:
                return compressed

        canonical = canonicalize_answer_for_question(question, answer, supporting_text=supporting_text)
        if canonical and canonical != answer:
            return canonical

        if "双路供电" in question and any(token in answer for token in ("双路供电", "两路")):
            return "是" if "是否" in question else "满足要求"

        return answer

    def _compress_binary_answer(self, answer: str, *, yes_value: str, no_value: str) -> str | None:
        return _compress_binary_text(answer, yes_value=yes_value, no_value=no_value)

    def _answer_from_ranges(self, question: str, text: str) -> str | None:
        requested = self._extract_range(question)
        provided = self._extract_range(text)
        if requested is None or provided is None:
            return None
        requested_low, requested_high, requested_unit = requested
        provided_low, provided_high, provided_unit = provided
        if requested_unit and provided_unit and requested_unit != provided_unit:
            if "湿度" in question:
                normalized_units = {requested_unit, provided_unit}
                if normalized_units == {"%", "℃"}:
                    requested_unit = "%"
                    provided_unit = "%"
                else:
                    return None
            else:
                return None
        if provided_low >= requested_low and provided_high <= requested_high:
            return "可以" if "是否可以" in question else "满足要求"
        overlap_low = max(requested_low, provided_low)
        overlap_high = min(requested_high, provided_high)
        overlap = overlap_high - overlap_low
        if overlap > 0 and any(token in question for token in ("是否可以", "处于", "保持")):
            requested_width = max(requested_high - requested_low, 1e-6)
            provided_width = max(provided_high - provided_low, 1e-6)
            overlap_ratio = overlap / min(requested_width, provided_width)
            if overlap_ratio >= 0.5:
                return "可以" if "是否可以" in question else "满足要求"
        return None

    def _extract_range(self, text: str) -> tuple[float, float, str | None] | None:
        match = _RANGE_RE.search(text)
        if match is None:
            return None
        unit = match.group("unit2") or match.group("unit")
        if unit == "％":
            unit = "%"
        if unit in {"°C", "°"}:
            unit = "℃"
        return float(match.group("low")), float(match.group("high")), unit

    def _extract_address(self, text: str) -> str | None:
        compact_text = re.sub(r"\s+", " ", text).strip()
        explicit_match = re.search(
            r"(?:位于|地址[:：]?)\s*(?P<addr>[^。；;\n]{8,120}?)(?=\s+[A-Z]\d+=|[。；;\n]|$)",
            compact_text,
            re.IGNORECASE,
        )
        if explicit_match is not None:
            candidate = explicit_match.group("addr").strip(" ：:（）()[]【】")
            if any(token in candidate for token in _ADDRESS_TOKENS):
                return candidate
        location_match = re.search(
            r"(?P<addr>(?:陕西省|陕西|西咸新区|咸阳市)[^。；;\n]{8,120}?)(?=\s+[A-Z]\d+=|[。；;\n]|$)",
            compact_text,
            re.IGNORECASE,
        )
        if location_match is None:
            return None
        candidate = location_match.group("addr").strip(" ：:（）()[]【】")
        if any(token in candidate for token in _ADDRESS_TOKENS):
            return candidate
        return None

    def _extract_name_from_hits(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> str | None:
        candidates: list[str] = []
        scope_hints = field.metadata.get("query_scope_hints") if isinstance(field.metadata, dict) else None
        if isinstance(scope_hints, list):
            for hint in scope_hints:
                normalized = str(hint).strip()
                if normalized:
                    candidates.append(normalized)

        for hit in block_hits[:5]:
            for section_part in hit.record.section_path:
                normalized = str(section_part).strip()
                if normalized:
                    candidates.append(normalized)
            file_name = str(hit.record.file_name).strip()
            if file_name:
                candidates.append(file_name)
            title_in_text = self._extract_section_title_from_text(hit.record.text)
            if title_in_text:
                candidates.append(title_in_text)

        scored_candidates: list[tuple[int, int, str]] = []
        seen: set[str] = set()
        for raw_candidate in candidates:
            normalized = self._normalize_name_candidate(raw_candidate)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            if not any(token in normalized for token in ("数据中心", "机房", "号楼", "楼")):
                continue
            score = 0
            if "数据中心" in normalized:
                score += 3
            if "机房" in normalized:
                score += 2
            if "号楼" in normalized or "楼" in normalized:
                score += 1
            scored_candidates.append((score, len(normalized), normalized))
        if not scored_candidates:
            return None
        scored_candidates.sort(reverse=True)
        return scored_candidates[0][2]

    def _extract_section_title_from_text(self, text: str) -> str | None:
        match = re.search(r"【Section】\s*(?P<title>[^\n>]+)", text)
        if match is None:
            return None
        return match.group("title").strip()

    def _normalize_name_candidate(self, text: str) -> str:
        normalized = re.sub(r"\s+", " ", text).strip()
        normalized = re.sub(r"\.(?:docx?|xlsx?|xlsb?|section_index)$", "", normalized, flags=re.IGNORECASE)
        normalized = re.sub(
            r"(维护能力知识库|知识库|情况说明介绍|section index|section_index)$",
            "",
            normalized,
            flags=re.IGNORECASE,
        ).strip()
        normalized = normalized.strip("【】[]()（）")
        if ">" in normalized:
            normalized = normalized.split(">", 1)[0].strip()
        if len(normalized) > 48:
            normalized = normalized[:48].strip()
        return normalized

    def _extract_concise_detail_snippet(self, question: str, text: str) -> str | None:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        relevant_lines = self._relevant_lines_for_question(question, lines)
        candidate_lines = relevant_lines or lines
        for line in candidate_lines:
            if line.startswith("【Section】") or line.startswith("【标题】"):
                continue
            if self._looks_like_table_locator_line(line):
                extracted = self._extract_value_from_row_like_line(question, line)
                if extracted is not None:
                    return extracted
                continue
            if len(line) <= 96:
                return line
            sentence = re.split(r"[。；;]", line)[0].strip()
            if 4 <= len(sentence) <= 96:
                return sentence
        compact = re.sub(r"\s+", " ", text).strip()
        if 4 <= len(compact) <= 96:
            return compact
        if len(compact) > 96:
            return compact[:96].rstrip("，,；;：: ")
        return None

    def _extract_structured_snippet(self, question: str, text: str) -> str | None:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        relevant_lines = self._relevant_lines_for_question(question, lines)
        for line in relevant_lines:
            if self._looks_like_table_locator_line(line):
                extracted = self._extract_value_from_row_like_line(question, line)
                if extracted is not None:
                    return extracted
        relevant_text = "\n".join(relevant_lines)
        if not relevant_text.strip():
            return None
        if "面积" in question:
            match = re.search(r"\d+(?:\.\d+)?\s*(?:m2|㎡|m²)", relevant_text, re.IGNORECASE)
            if match is not None:
                return match.group(0)
        if any(token in question for token in ("数量", "功率", "容量", "规格", "尺寸", "U位")):
            match = re.search(
                r"\d+(?:\.\d+)?\s*(?:台|个|路|kw|kva|w|u|U|m2|㎡|m²|cm|mm|小时|分钟|天|年|月|%)",
                relevant_text,
                re.IGNORECASE,
            )
            if match is not None:
                return match.group(0)
        return self._extract_concise_detail_snippet(question, relevant_text)

    def _extract_generic_forced_value(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> str | None:
        if not block_hits:
            return None
        first_hit = block_hits[0]
        if first_hit.record.block_type == BlockType.TABLE_ROW:
            cells = self._ordered_cells(first_hit.record.metadata.get("cells"))
            meaningful_values = [
                value
                for _coordinate, _column_index, value in cells
                if value
                and not _is_header_like_text(value)
                and not _is_material_like_text(value)
                and len(value.strip()) > 1
                and not self._looks_like_table_locator_line(value)
            ]
            if meaningful_values:
                candidate = meaningful_values[-1].strip()
                if len(candidate) <= 96 and self._line_relevance_score(field.display_name, candidate) > 0:
                    return candidate
        snippet = self._extract_concise_detail_snippet(field.display_name, first_hit.record.text)
        if snippet:
            return snippet
        section_title = self._extract_section_title_from_text(first_hit.record.text)
        if section_title and self._line_relevance_score(field.display_name, section_title) > 0:
            return section_title
        return None

    def _relevant_lines_for_question(self, question: str, lines: list[str]) -> list[str]:
        scored_lines = [
            (self._line_relevance_score(question, line), line)
            for line in lines
            if line and not line.startswith("【Section】") and not line.startswith("【标题】")
        ]
        positives = [line for score, line in scored_lines if score > 0]
        return positives

    def _line_relevance_score(self, question: str, line: str) -> int:
        normalized_line = normalize_text(line)
        if not normalized_line:
            return 0
        score = 0
        for token in _extract_subject_tokens(question):
            normalized_token = normalize_text(token)
            if normalized_token and normalized_token in normalized_line:
                score += 1
        if "当前温湿度" in question and any(token in normalized_line for token in ("温度", "湿度")):
            score += 1
        if "机房面积" in question and "面积" in normalized_line:
            score += 1
        if "供电模式" in question and any(token in normalized_line for token in ("供电", "a路", "b路", "双路")):
            score += 1
        if "pdu" in normalize_text(question) and "pdu" in normalized_line:
            score += 1
        return score

    def _looks_like_table_locator_line(self, text: str) -> bool:
        normalized = re.sub(r"\s+", " ", text).strip()
        if not normalized:
            return False
        if re.match(r"^[A-Z]\d+=", normalized):
            return True
        return normalized.count(" | ") >= 2 and normalized.count("=") >= 2

    def _is_forced_value_reasonable(self, question: str, value: str) -> bool:
        normalized = value.strip()
        if not normalized:
            return False
        if _is_header_like_text(normalized) or _is_material_like_text(normalized):
            return False
        if self._looks_like_question_text(normalized):
            return False
        if self._looks_like_table_locator_line(normalized):
            return False
        if "当前温湿度" in question:
            return _contains_numeric_signal(normalize_text(normalized)) and any(
                token in normalized for token in ("℃", "%", "温", "湿")
            )
        if "机房面积" in question:
            return _contains_numeric_signal(normalize_text(normalized)) and any(
                token in normalized.lower() for token in ("m2", "㎡", "m²")
            )
        if any(token in question for token in ("数量", "功率", "容量", "规格", "尺寸", "U位")):
            return _contains_numeric_signal(normalize_text(normalized))
        if "名称" in question and "地址" not in question:
            return not any(token in normalized for token in ("路", "大道", "街", "区", "位于"))
        return True

    def _extract_value_from_row_like_line(self, question: str, line: str) -> str | None:
        parts = [part.strip() for part in line.split("|") if part.strip()]
        values: list[str] = []
        for part in parts:
            if "=" in part:
                _, raw_value = part.split("=", 1)
                value = raw_value.strip()
            else:
                value = part.strip()
            if not value or _is_header_like_text(value) or _is_material_like_text(value):
                continue
            if value.isdigit() or self._looks_like_question_text(value):
                continue
            if value in _SHORT_BINARY_ANSWERS and question_requires_structured_value(question):
                continue
            values.append(value)
        if not values:
            return None
        for candidate in reversed(values):
            if self._is_forced_value_reasonable(question, candidate):
                return candidate
        return None

    def _looks_like_question_text(self, text: str) -> bool:
        normalized = re.sub(r"\s+", " ", text).strip()
        if not normalized:
            return False
        return (
            "是否" in normalized
            or "有无" in normalized
            or normalized.endswith("？")
            or normalized.endswith("?")
            or normalized.startswith("提供")
            or normalized.startswith("记录")
        )

    def _review_placeholder(self, question: str) -> str:
        if binary_labels(question) != (None, None):
            return "待确认"
        if question_requires_structured_value(question):
            return "待人工确认"
        if question_requires_detailed_answer(question):
            return "待人工确认"
        return "待确认"

    def _ordered_cells(self, cells: object) -> list[tuple[str, int, str]]:
        if not isinstance(cells, dict):
            return []
        ordered: list[tuple[str, int, str]] = []
        for coordinate, value in cells.items():
            text = str(value).strip()
            if not text:
                continue
            column_index = self._column_index(str(coordinate))
            if column_index is None:
                continue
            ordered.append((str(coordinate), column_index, text))
        ordered.sort(key=lambda item: item[1])
        return ordered

    def _should_skip_table_row(self, hit: RetrievedBlock) -> bool:
        metadata = hit.record.metadata or {}
        if metadata.get("is_header_row"):
            return True
        row_header = str(metadata.get("row_header", "")).strip()
        if _is_header_like_text(row_header):
            return True
        cells = metadata.get("cells")
        if isinstance(cells, dict):
            values = [str(value).strip() for value in cells.values() if str(value).strip()]
            header_like_count = sum(1 for value in values if _is_header_like_text(value))
            if values and header_like_count >= max(2, len(values) - 1):
                return True
        return False

    def _contains_not_applicable(self, answer: str, supporting_text: str) -> bool:
        combined = f"{answer} {supporting_text}"
        return any(token in combined for token in _NOT_APPLICABLE_TOKENS)

    def _extract_precision_air_conditioning_absence(
        self,
        question: str,
        answer: str,
        supporting_text: str,
    ) -> str | None:
        if "精密空调" not in question:
            return None
        combined = f"{answer} {supporting_text}"
        if any(token in combined for token in ("无精密空调", "未配置精密空调", "未采用精密空调", "未配置此类空调")):
            return "无精密空调"
        return None

    def _extract_generator_voltage(self, question: str, answer: str, *, supporting_text: str) -> str | None:
        if "柴油发电机" not in question:
            return None
        combined = f"{answer} {supporting_text}"
        normalized = normalize_text(combined)
        if "10kv" in normalized and "中压" in combined and "柴油发电机" in combined:
            return "10KV中压"
        if "400v" in normalized and "低压" in combined and "柴油发电机" in combined:
            return "400V低压"
        return None

    def _extract_generator_test_cycle(self, question: str, answer: str, *, supporting_text: str) -> str | None:
        if not any(token in question for token in ("空载", "带载", "测试记录", "固定周期")):
            return None
        combined = f"{answer} {supporting_text}"
        if "柴油发电机" not in combined:
            return None
        empty_cycle = self._extract_cycle_label(combined, keyword="空载")
        load_cycle = self._extract_cycle_label(combined, keyword="带载")
        if empty_cycle or load_cycle:
            parts: list[str] = []
            if empty_cycle:
                parts.append(f"空载/{empty_cycle}")
            if load_cycle:
                parts.append(f"带载/{load_cycle}")
            return "、".join(parts)
        return None

    def _extract_cycle_label(self, text: str, *, keyword: str) -> str | None:
        match = re.search(rf"{keyword}[^\n，。,；;]{{0,12}}(每月|月度|季度|每季度|周|每周|天|每天|年|每年)", text)
        if match is None:
            return None
        token = match.group(1)
        if "季度" in token:
            return "季度"
        if "月" in token:
            return "月"
        if "周" in token:
            return "周"
        if "天" in token:
            return "天"
        if "年" in token:
            return "年"
        return token

    def _column_index(self, coordinate: str) -> int | None:
        a1_match = _A1_COORDINATE_RE.match(coordinate)
        if a1_match is not None:
            value = 0
            for char in a1_match.group("col").upper():
                value = value * 26 + (ord(char) - 64)
            return value
        r1c1_match = _R1C1_COORDINATE_RE.match(coordinate)
        if r1c1_match is not None:
            return int(r1c1_match.group("col"))
        return None

    def _build_from_review_patterns(
        self,
        field: FormField,
        block_hits: list[RetrievedBlock],
    ) -> DirectAnswerCandidate | None:
        if not block_hits:
            return None
        question = field.display_name
        combined_text = " ".join(hit.record.text.strip() for hit in block_hits[:5] if hit.record.text.strip())
        normalized_question = normalize_text(question)
        normalized_text = normalize_text(combined_text)
        evidence_score = max((hit.score for hit in block_hits[:5]), default=0.0)
        primary_hit = block_hits[0]

        def candidate(value: str, strategy: str, *, confidence_bonus: float = 0.0) -> DirectAnswerCandidate:
            confidence = min(0.64, 0.34 + evidence_score * 0.30 + confidence_bonus)
            return DirectAnswerCandidate(
                value=value,
                confidence=confidence,
                primary_hit=primary_hit,
                strategy=strategy,
            )

        if (
            "10kv" in normalized_question
            and any(token in question for token in ("变电站", "市电", "负载"))
            and "10kv" in normalized_text
            and any(token in combined_text for token in ("双路供电", "两路进线", "两路市电", "两个不同的上级变电站"))
        ):
            return candidate("是" if "是否" in question else "满足要求", "multi_block_requirement_review")

        if "油库" in question or "油站" in question:
            has_storage = any(token in combined_text for token in ("油罐", "油库"))
            has_agreement = any(token in combined_text for token in ("供油协议", "长期供油", "应急供油协议"))
            if has_storage and has_agreement:
                return candidate("有/有", "oil_storage_protocol_review", confidence_bonus=0.06)
            if has_agreement:
                return candidate("有", "multi_block_partial_review")

        if "所有机柜" in question and "双路供电" in question and any(
            token in combined_text for token in ("双UPS", "双路供电", "不存在假双路", "双HVDC")
        ):
            return candidate("满足要求", "multi_block_requirement_review", confidence_bonus=0.04)

        if "冷却塔补水" in question and any(
            token in combined_text for token in ("快速补水", "补水泵", "不存在单点", "双路供水", "自备井")
        ):
            return candidate("满足要求", "multi_block_requirement_review")

        if any(token in question for token in ("控湿设备", "恒湿机")) and any(
            token in combined_text for token in ("恒湿机", "控湿")
        ):
            return candidate("满足要求", "keyword_requirement_review")

        if "动环监控系统" in question and any(
            token in combined_text for token in ("接入动环系统", "动环实时采集", "已接入", "接入监控")
        ):
            return candidate("有", "dynamic_env_monitor_review")

        if "视频监控系统" in question and any(
            token in combined_text for token in ("视频监控系统", "CCTV", "摄像头")
        ) and any(token in combined_text for token in ("存储", "监视", "监控")):
            return candidate("满足" if "满足" in question else "有", "video_monitor_review")

        if "北向接口" in question and any(
            token in combined_text for token in ("动环实时采集", "已接入", "接入监控", "实时采集")
        ):
            return candidate("是", "northbound_interface_review")

        if "扩容" in question and any(
            token in combined_text for token in ("根据客户需求进行带宽能力的提供", "满足业务可持续发展", "带宽能力的提供")
        ):
            return candidate("根据客户需求进行带宽能力的提供", "bandwidth_expansion_review")

        if "ddos" in normalized_question and any(token in normalized_text for token in ("ddos", "清洗", "防护")):
            return candidate("具备抗DDoS防护和清洗能力", "ddos_capability_review")

        if "网络监控" in question and any(token in combined_text for token in ("丢包率0%", "时延小于", "跳数")):
            return candidate("满足", "network_monitor_review")

        if "入楼管井" in question and any(
            token in combined_text for token in ("双V字", "双跨双V字", "两套", "骨干网设备", "省网设备", "上联")
        ):
            return candidate("移动IDC机房出口满足双路由", "network_route_review")

        if "地址" in question:
            address_value = self._extract_address(combined_text)
            if address_value is not None:
                return candidate(address_value, "address_review", confidence_bonus=0.08)

        return None
