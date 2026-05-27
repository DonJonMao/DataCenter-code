from __future__ import annotations

import re
from hashlib import md5
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from datacenter_rag.config import ParserSettings
from datacenter_rag.document_ir.models import BlockLocation, BlockType, DocumentBlock, DocumentIR, ParseTrace
from datacenter_rag.parsers.base import BaseParser
from datacenter_rag.parsers.tabular import build_tabular_row_metadata
from datacenter_rag.utils.files import compute_sha256


class DocxParser(BaseParser):
    _MARKER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
        (
            "cn_ordinal",
            re.compile(r"^(?P<marker>[一二三四五六七八九十百千]+)、\s*(?P<body>\S.*)$"),
        ),
        (
            "wrapped_cn_ordinal",
            re.compile(r"^(?P<marker>(?:[（(][一二三四五六七八九十百千]+[)）]|[\[【][一二三四五六七八九十百千]+[\]】]))\s*(?P<body>\S.*)$"),
        ),
        (
            "arabic_comma",
            re.compile(r"^(?P<marker>\d+)、\s*(?P<body>\S.*)$"),
        ),
        (
            "arabic_dot",
            re.compile(r"^(?P<marker>\d+[\.．])\s*(?P<body>\S.*)$"),
        ),
        (
            "paren_arabic_cn",
            re.compile(r"^(?P<marker>(?:[（(]\d+[)）]|[\[【]\d+[\]】]))\s*(?P<body>\S.*)$"),
        ),
        (
            "arabic_paren_suffix",
            re.compile(r"^(?P<marker>\d+[)）])\s*(?P<body>\S.*)$"),
        ),
    )
    _SENTENCE_LIKE_TERMS: tuple[str, ...] = (
        "采用",
        "位于",
        "配置",
        "设置",
        "引入",
        "安装",
        "具备",
        "满足",
        "分为",
        "包括",
    )

    def __init__(self, settings: ParserSettings) -> None:
        self.settings = settings

    def _make_section_id(self, *, file_hash: str, section_path: list[str]) -> str:
        section_key = " > ".join(section_path) if section_path else "__root__"
        return md5(f"{file_hash}:{section_key}".encode("utf-8")).hexdigest()[:16]

    def _extract_style_heading_level(self, style_name: str) -> int | None:
        normalized = style_name.strip().lower()
        if not normalized:
            return None
        if "heading" in normalized or normalized.startswith("标题"):
            level_match = re.search(r"(\d+)", normalized)
            return int(level_match.group(1)) if level_match else 1
        return None

    def _heading_style_signal(self, style_name: str) -> float:
        if self._extract_style_heading_level(style_name) is not None:
            return 1.0
        normalized = style_name.strip().lower()
        if "列出段落" in style_name or normalized.startswith("list paragraph"):
            return 0.35
        return 0.0

    def _match_heading_marker(self, text: str) -> tuple[str, str] | None:
        stripped = text.strip()
        for marker_kind, pattern in self._MARKER_PATTERNS:
            match = pattern.match(stripped)
            if match:
                return marker_kind, match.group("body").strip()
        return None

    def _looks_like_heading_body(
        self,
        body: str,
        *,
        style_signal: float,
    ) -> bool:
        compact = re.sub(r"\s+", "", body)
        if not compact:
            return False
        if len(compact) > 40:
            return False
        if any(char in compact for char in "。！？!?；;"):
            return False
        if style_signal < 1.0 and any(char in compact for char in "，,：:"):
            return False
        if style_signal < 1.0 and len(compact) >= 12:
            if any(term in compact for term in self._SENTENCE_LIKE_TERMS):
                return False
        return True

    def _detect_heading(
        self,
        text: str,
        *,
        style_name: str,
    ) -> tuple[bool, int | None, str | None, str | None]:
        style_level = self._extract_style_heading_level(style_name)
        if style_level is not None:
            return True, style_level, "style", None

        marker_match = self._match_heading_marker(text)
        if marker_match is None:
            return False, None, None, None

        marker_kind, body = marker_match
        style_signal = self._heading_style_signal(style_name)
        if not self._looks_like_heading_body(body, style_signal=style_signal):
            return False, None, None, None
        return True, None, marker_kind, marker_kind

    def _resolve_marker_level(
        self,
        marker_family: str,
        *,
        current_section: list[str],
        family_levels: dict[str, int],
    ) -> int:
        if marker_family in family_levels:
            return family_levels[marker_family]
        inferred_level = len(current_section) + 1 if current_section else 1
        family_levels[marker_family] = inferred_level
        return inferred_level

    def _iter_body_items(self, document: DocxDocument):
        for child in document.element.body.iterchildren():
            if isinstance(child, CT_P):
                yield Paragraph(child, document)
            elif isinstance(child, CT_Tbl):
                yield Table(child, document)

    def _extract_doc_date(self, blocks: list[DocumentBlock]) -> str | None:
        candidate_text = "\n".join(block.text for block in blocks[:50] if block.text.strip())
        date_match = re.search(r"(20\d{2}年\d{1,2}月\d{1,2}日)", candidate_text)
        if date_match:
            return date_match.group(1)
        return None

    def _extract_paragraph_proof_refs(
        self,
        paragraph: Paragraph,
        *,
        file_hash: str,
        source_path: str,
        container: str,
        table_index: int | None = None,
        row_index: int | None = None,
        cell_index: int | None = None,
    ) -> list[dict[str, object]]:
        proof_refs: list[dict[str, object]] = []
        seen_rel_ids: set[str] = set()
        for blip in paragraph._p.xpath(".//*[local-name()='blip']"):
            rel_id = blip.get(qn("r:embed"))
            if not rel_id or rel_id in seen_rel_ids:
                continue
            seen_rel_ids.add(rel_id)
            image_part = paragraph.part.related_parts.get(rel_id)
            proof_refs.append(
                {
                    "proof_id": md5(
                        f"{file_hash}:{container}:{table_index}:{row_index}:{cell_index}:{rel_id}".encode("utf-8")
                    ).hexdigest()[:16],
                    "kind": "image",
                    "source_path": source_path,
                    "container": container,
                    "rel_id": rel_id,
                    "partname": str(image_part.partname) if image_part is not None else None,
                    "content_type": getattr(image_part, "content_type", None),
                    "table_index": table_index,
                    "row_index": row_index,
                    "cell_index": cell_index,
                }
            )
        return proof_refs

    def parse(self, path: str | Path) -> DocumentIR:
        file_path = Path(path)
        document = Document(file_path)
        file_hash = compute_sha256(file_path)
        blocks: list[DocumentBlock] = []
        warnings: list[str] = []
        current_section: list[str] = []
        markdown_lines: list[str] = []
        known_marker_levels: dict[str, int] = {}
        paragraph_index = 0
        table_index = 0

        for item in self._iter_body_items(document):
            if isinstance(item, Paragraph):
                text = item.text.strip()
                proof_refs = self._extract_paragraph_proof_refs(
                    item,
                    file_hash=file_hash,
                    source_path=str(file_path),
                    container="paragraph",
                )
                if not text and not proof_refs and not self.settings.include_empty_paragraphs:
                    paragraph_index += 1
                    continue
                style_name = ""
                if item.style is not None and item.style.name:
                    style_name = item.style.name
                is_heading, level, heading_source, marker_family = self._detect_heading(
                    text,
                    style_name=style_name,
                )
                if is_heading:
                    if level is None:
                        assert marker_family is not None
                        level = self._resolve_marker_level(
                            marker_family,
                            current_section=current_section,
                            family_levels=known_marker_levels,
                        )
                    current_section = current_section[: max(level - 1, 0)] + [text]
                    if text:
                        markdown_lines.append(f"{'#' * min(level, 6)} {text}")
                    elif proof_refs:
                        markdown_lines.append(f"{'#' * min(level, 6)} [proof:image]")
                    block_type = BlockType.HEADING
                else:
                    if text:
                        markdown_lines.append(text)
                    elif proof_refs:
                        markdown_lines.append("[proof:image]")
                    block_type = BlockType.PARAGRAPH
                metadata = {"proof_refs": proof_refs} if proof_refs else {}
                if is_heading and level is not None:
                    metadata["heading_level"] = level
                    metadata["heading_source"] = heading_source
                    if marker_family is not None:
                        metadata["heading_family"] = marker_family
                blocks.append(
                    DocumentBlock(
                        block_id=f"{file_hash[:8]}-p-{paragraph_index}",
                        block_type=block_type,
                        text=text,
                        section_id=self._make_section_id(file_hash=file_hash, section_path=current_section),
                        section_path=list(current_section),
                        location=BlockLocation(paragraph_index=paragraph_index),
                        metadata=metadata,
                    )
                )
                paragraph_index += 1
                continue

            previous_rows: list[dict[str, object]] = []
            for row_index, row in enumerate(item.rows):
                cell_entries: list[tuple[str, int, str]] = []
                proof_refs: list[dict[str, object]] = []
                for cell_index, cell in enumerate(row.cells, start=1):
                    cell_text = cell.text.strip()
                    if cell_text:
                        cell_entries.append((f"C{cell_index}", cell_index, cell_text))
                    for paragraph in cell.paragraphs:
                        proof_refs.extend(
                            self._extract_paragraph_proof_refs(
                                paragraph,
                                file_hash=file_hash,
                                source_path=str(file_path),
                                container="table_row",
                                table_index=table_index,
                                row_index=row_index,
                                cell_index=cell_index,
                            )
                        )
                if not cell_entries and not proof_refs:
                    continue
                text = " | ".join(value for _coordinate, _column_index, value in cell_entries)
                metadata, snapshot = build_tabular_row_metadata(
                    row_index=row_index,
                    cell_entries=cell_entries,
                    previous_rows=previous_rows,
                    proof_refs=proof_refs,
                    extra_metadata={"table_index": table_index},
                )
                blocks.append(
                    DocumentBlock(
                        block_id=f"{file_hash[:8]}-t-{table_index}-{row_index}",
                        block_type=BlockType.TABLE_ROW,
                        text=text,
                        section_id=self._make_section_id(file_hash=file_hash, section_path=current_section),
                        section_path=list(current_section),
                        location=BlockLocation(row_index=row_index),
                        metadata=metadata,
                    )
                )
                markdown_lines.append(f"| {text or '[proof:image]'} |")
                if cell_entries:
                    previous_rows.append(snapshot)
            table_index += 1

        doc_date = self._extract_doc_date(blocks)
        if not blocks:
            warnings.append("No blocks extracted from document.")

        return DocumentIR(
            document_id=file_hash[:12],
            file_name=file_path.name,
            doc_type="word",
            source_path=str(file_path),
            doc_date=doc_date,
            markdown_snapshot="\n".join(markdown_lines),
            blocks=blocks,
            parse_trace=ParseTrace(parser_name="docx_parser", warnings=warnings),
        )
