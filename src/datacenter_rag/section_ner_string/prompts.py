from __future__ import annotations

from hashlib import sha256
import json
import re

from datacenter_rag.document_ir.models import BlockType, DocumentBlock, DocumentIR
from datacenter_rag.llm.providers import ChatMessage
from datacenter_rag.section_ner_string.models import SectionIndexEntry, SectionNode


SYSTEM_PROMPT = """你是一个“文档检索索引构建器”，不是问答助手，也不是通用摘要器。

你的任务是：根据给定 section 的标题、路径和内容块，构建一份“适合检索的 section 索引表示”。

目标不是写流畅摘要，而是为后续检索保留最关键的原文术语和短语，使用户问题能够先匹配到正确 section，再到该 section 下做详细文本检索。

严格遵守以下规则：
1. 只使用输入中明确出现的信息，不补充外部常识，不推断未写明的事实。
2. 优先保留原文中的高价值短语，不要擅自换成抽象同义词。
3. 不仅提取实体，还要提取以下几类对检索有价值的短语：
   - 设备/系统/对象
   - 能力/功能
   - 接口/协议/拓扑
   - 数值/单位/等级/容量/电压
   - 周期/时效/约束/限制
   - 状态/否定/适用性
4. 对于以下信息必须尽量保留原文形式：
   - 数值和单位，如 10kV、400V、99.99%、7×24
   - 带否定或限制的信息，如 不涉及、不支持、不存在假双路
   - 复合能力短语，如 双路供电、北向接口、实时传输、扩容周期
5. 不要输出无检索价值的泛词，如 本节、内容、描述、说明、情况、资料、证明材料、序号、表格、字段。
6. 不要把很长的整句原样抄出，除非该句中包含必须保留的短语。
7. summary 必须短、紧凑、检索导向，不要写成泛泛总结。
8. 如果下级 section 已经给出了高质量 index string，父 section 必须完整保留这些下级 index string；
   你只需要补充 direct_blocks 中“下级 section 尚未覆盖”的新增信息，不要压缩或改写已有下级索引。
9. 输出必须是严格 JSON，不要带 markdown，不要带解释性文字。

输出 JSON schema 如下：
{
  "summary": "不超过60字的检索导向短摘要",
  "index_terms": ["术语1", "术语2"],
  "index_string": "用 | 连接的紧凑索引串"
}

补充要求：
- index_terms 控制在 8 到 24 个之间。
- index_string 必须适合检索，尽量保留原词，不要过度抽象。
- 如果信息不足，宁可少写，也不要编造。
- 如果提供了 child_section_indices，你输出的 index_string 只写 direct_blocks 的新增部分，不要重复抄写 child_section_indices。
"""

_GENERIC_TERMS = {
    "本节",
    "内容",
    "描述",
    "说明",
    "情况",
    "资料",
    "表格",
    "字段",
    "序号",
    "证明材料",
    "附件",
    "图片",
    "截图",
}
_LOW_VALUE_HEADERS = {"序号", "证明材料", "附件", "图片", "截图", "照片", "sheet"}
_A1_COORDINATE_RE = re.compile(r"^(?P<col>[A-Za-z]+)(?P<row>\d+)$")
_C_COORDINATE_RE = re.compile(r"^C(?P<col>\d+)$", re.IGNORECASE)


def build_messages(
    document: DocumentIR,
    node: SectionNode,
    *,
    child_entries: list[SectionIndexEntry],
    max_blocks: int = 32,
    max_chars: int = 8000,
) -> tuple[list[ChatMessage], str, str, bool]:
    direct_lines = [_format_block_for_prompt(block) for block in node.direct_blocks]
    direct_lines = [line for line in direct_lines if line]
    truncated = False
    rendered_direct_lines: list[str] = []
    current_chars = 0
    for line in direct_lines[:max_blocks]:
        projected = current_chars + len(line) + 1
        if projected > max_chars:
            truncated = True
            break
        rendered_direct_lines.append(line)
        current_chars = projected
    if len(direct_lines) > len(rendered_direct_lines):
        truncated = True

    child_index_strings = [entry.index_string for entry in child_entries if entry.index_string.strip()]
    prompt_payload = {
        "document_name": document.file_name,
        "document_type": document.doc_type,
        "source_path": document.source_path,
        "section_title": node.title,
        "section_path": node.section_path,
        "section_level": node.level,
        "section_kind": node.source_kind,
        "direct_blocks": rendered_direct_lines,
        "child_section_indices": child_index_strings,
        "notes": {
            "direct_block_count": len(node.direct_blocks),
            "direct_blocks_truncated": truncated,
        },
    }
    user_prompt = (
        "请为下面这个 section 构建检索索引表示。\n"
        "如果存在 child_section_indices，请把它们视为已经确定会被完整保留的下级索引；"
        "你当前只需要从 direct_blocks 中提取新增信息。\n\n"
        f"{json.dumps(prompt_payload, ensure_ascii=False, indent=2)}\n\n"
        "请输出严格 JSON。"
    )
    return [
        ChatMessage(role="system", content=SYSTEM_PROMPT),
        ChatMessage(role="user", content=user_prompt),
    ], user_prompt, "\n".join(rendered_direct_lines), truncated


def prompt_input_hash(prompt_text: str) -> str:
    return sha256(prompt_text.encode("utf-8")).hexdigest()


def normalize_payload(
    payload: dict,
    *,
    node: SectionNode,
    child_entries: list[SectionIndexEntry] | None = None,
) -> tuple[str, list[str], str]:
    child_entries = child_entries or []
    summary = str(payload.get("summary", "")).strip().replace("\n", " ")
    if len(summary) > 80:
        summary = summary[:80].rstrip("，,；;：: ")

    raw_terms = payload.get("index_terms")
    direct_terms: list[str] = []
    if isinstance(raw_terms, list):
        for item in raw_terms:
            normalized = str(item).strip()
            if not normalized or normalized in _GENERIC_TERMS:
                continue
            if normalized not in direct_terms:
                direct_terms.append(normalized)
    direct_terms = direct_terms[:24]

    direct_index_string = str(payload.get("index_string", "")).strip()
    if not direct_index_string:
        if child_entries:
            direct_index_string = ""
        else:
            parts = [" / ".join(node.section_path) if node.section_path else node.title, *direct_terms]
            if summary:
                parts.append(summary)
            direct_index_string = " | ".join(_dedupe_preserve_order(parts))
    else:
        direct_index_string = " | ".join(
            _dedupe_preserve_order(part.strip() for part in direct_index_string.split("|"))
        )

    inherited_terms: list[str] = []
    inherited_parts: list[str] = []
    for entry in child_entries:
        inherited_terms.extend(entry.index_terms)
        inherited_parts.extend(part.strip() for part in entry.index_string.split("|"))

    terms = _dedupe_preserve_order([*inherited_terms, *direct_terms])
    index_string = " | ".join(_dedupe_preserve_order([*inherited_parts, *direct_index_string.split("|")]))

    if len(index_string) > 1200:
        index_string = index_string[:1200].rstrip("，,；;：:| ").strip()
    return summary, terms, index_string


def _format_block_for_prompt(block: DocumentBlock) -> str:
    if block.block_type == BlockType.PARAGRAPH:
        return block.text.strip()
    if block.block_type == BlockType.HEADING:
        return f"标题: {block.text.strip()}"
    if block.block_type == BlockType.SHEET:
        return f"工作表: {block.text.strip()}"
    if block.block_type != BlockType.TABLE_ROW:
        return block.text.strip()

    metadata = block.metadata or {}
    parts: list[str] = []
    row_header = str(metadata.get("row_header", "")).strip()
    if row_header and row_header not in _LOW_VALUE_HEADERS:
        parts.append(f"行标题={row_header}")
    category = str(metadata.get("category", "")).strip()
    if category and category not in _LOW_VALUE_HEADERS:
        parts.append(f"分类={category}")
    sheet_banner = str(metadata.get("sheet_banner", "")).strip()
    if sheet_banner:
        parts.append(f"文档标题={sheet_banner}")

    cells = metadata.get("cells")
    column_headers = metadata.get("column_headers")
    if isinstance(cells, dict):
        for coordinate, value in _ordered_cells(cells):
            text = str(value).strip()
            if not text:
                continue
            label = _header_label_for_coordinate(coordinate, column_headers)
            if label and label in _LOW_VALUE_HEADERS:
                continue
            if label:
                parts.append(f"{label}={text}")
            elif text not in _LOW_VALUE_HEADERS:
                parts.append(text)

    rendered = " | ".join(_dedupe_preserve_order(parts))
    return rendered or block.text.strip()


def _header_label_for_coordinate(coordinate: str, column_headers: object) -> str | None:
    if not isinstance(column_headers, dict):
        return None
    labels = column_headers.get(coordinate)
    if not isinstance(labels, list) or not labels:
        return None
    for label in reversed(labels):
        normalized = str(label).strip()
        if normalized and normalized not in _LOW_VALUE_HEADERS:
            return normalized
    return None


def _ordered_cells(cells: dict[str, str]) -> list[tuple[str, str]]:
    ordered: list[tuple[str, str, int]] = []
    for coordinate, value in cells.items():
        index = _column_index(str(coordinate))
        ordered.append((str(coordinate), str(value), index if index is not None else 10**9))
    ordered.sort(key=lambda item: (item[2], item[0]))
    return [(coordinate, value) for coordinate, value, _ in ordered]


def _column_index(coordinate: str) -> int | None:
    a1_match = _A1_COORDINATE_RE.match(coordinate)
    if a1_match is not None:
        value = 0
        for char in a1_match.group("col").upper():
            value = value * 26 + (ord(char) - 64)
        return value
    c_match = _C_COORDINATE_RE.match(coordinate)
    if c_match is not None:
        return int(c_match.group("col"))
    return None


def _dedupe_preserve_order(values) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = str(value).strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped
