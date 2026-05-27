from __future__ import annotations

from hashlib import md5
from pathlib import Path
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl
import xlrd
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl.utils import get_column_letter
from pyxlsb import open_workbook as open_xlsb

from datacenter_rag.config import ParserSettings
from datacenter_rag.document_ir.models import BlockLocation, BlockType, DocumentBlock, DocumentIR, ParseTrace
from datacenter_rag.parsers.base import BaseParser
from datacenter_rag.parsers.tabular import build_tabular_row_metadata
from datacenter_rag.utils.files import compute_sha256


class ExcelParser(BaseParser):
    _HEADER_KEYWORDS: tuple[str, ...] = ("序号", "类别", "能力描述", "是否满足", "证明材料")
    _DISPIMG_PATTERN = re.compile(r"(?:_xlfn\.)?DISPIMG\(\s*\"(?P<image_id>ID_[A-Z0-9]+)\"\s*,\s*1\s*\)")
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
            re.compile(r"^(?P<marker>\d+、)\s*(?P<body>\S.*)$"),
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
    _PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
    _OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    _MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    _DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
    _DRAWING_MAIN_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
    _WPS_CELLIMAGE_NS = "http://www.wps.cn/officeDocument/2017/etCustomData"

    def __init__(self, settings: ParserSettings) -> None:
        self.settings = settings

    def _make_section_id(self, *, file_hash: str, section_path: list[str]) -> str:
        section_key = " > ".join(section_path) if section_path else "__root__"
        return md5(f"{file_hash}:{section_key}".encode("utf-8")).hexdigest()[:16]

    def _iter_openpyxl_rows(self, sheet):
        if self.settings.max_rows_per_sheet is None:
            return sheet.iter_rows()
        return sheet.iter_rows(max_row=self.settings.max_rows_per_sheet)

    def _iter_xls_row_indexes(self, sheet) -> range:
        if self.settings.max_rows_per_sheet is None:
            return range(sheet.nrows)
        return range(min(sheet.nrows, self.settings.max_rows_per_sheet))

    def _iter_xlsb_rows(self, sheet):
        for row_index, row in enumerate(sheet.rows(), start=1):
            if self.settings.max_rows_per_sheet is not None and row_index > self.settings.max_rows_per_sheet:
                break
            yield row_index, row

    def _detect_header_schema(
        self,
        sampled_rows: list[tuple[int, list[tuple[str, int, str]]]],
    ) -> tuple[int | None, int | None]:
        header_row_index: int | None = None
        category_column_index: int | None = None
        best_score = -1
        for row_index, cell_entries in sampled_rows:
            score = 0
            local_category_col: int | None = None
            for _coordinate, column_index, value in cell_entries:
                normalized = value.strip()
                if not normalized:
                    continue
                for keyword in self._HEADER_KEYWORDS:
                    if keyword in normalized:
                        score += 1
                        if keyword == "类别":
                            local_category_col = column_index
                        break
            if score > best_score:
                best_score = score
                header_row_index = row_index if score > 0 else header_row_index
                if local_category_col is not None:
                    category_column_index = local_category_col
        return header_row_index, category_column_index

    def _build_openpyxl_merged_row_titles(self, sheet) -> dict[int, str]:
        titles: dict[int, str] = {}
        for merged_range in sheet.merged_cells.ranges:
            if merged_range.min_row != merged_range.max_row:
                continue
            if merged_range.max_col <= merged_range.min_col:
                continue
            value = sheet.cell(merged_range.min_row, merged_range.min_col).value
            text = "" if value is None else str(value).strip()
            if not text:
                continue
            titles[merged_range.min_row] = text
        return titles

    def _build_openpyxl_vertical_category_sections(
        self,
        sheet,
        *,
        category_column_index: int | None,
        header_row_index: int | None,
    ) -> dict[int, dict[str, object]]:
        if category_column_index is None:
            return {}
        sections: dict[int, dict[str, object]] = {}
        for merged_range in sheet.merged_cells.ranges:
            if merged_range.min_col != merged_range.max_col:
                continue
            if merged_range.min_col != category_column_index:
                continue
            if merged_range.max_row <= merged_range.min_row:
                continue
            if header_row_index is not None and merged_range.min_row <= header_row_index:
                continue
            value = sheet.cell(merged_range.min_row, merged_range.min_col).value
            title = "" if value is None else str(value).strip()
            if not title:
                continue
            sections[merged_range.min_row] = {
                "title": title,
                "start_row": merged_range.min_row,
                "end_row": merged_range.max_row,
            }
        return sections

    def _match_heading_marker(self, text: str) -> tuple[str, str] | None:
        stripped = text.strip()
        for marker_family, pattern in self._MARKER_PATTERNS:
            match = pattern.match(stripped)
            if match:
                return marker_family, match.group("body").strip()
        return None

    def _looks_like_heading_body(self, body: str) -> bool:
        compact = re.sub(r"\s+", "", body)
        if not compact:
            return False
        if len(compact) > 40:
            return False
        if any(char in compact for char in "。！？!?；;"):
            return False
        if any(char in compact for char in "，,：:"):
            return False
        if len(compact) >= 12 and any(term in compact for term in self._SENTENCE_LIKE_TERMS):
            return False
        return True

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

    def _resolve_heading_row(
        self,
        *,
        title: str,
        row_index: int,
        header_row_index: int | None,
        current_section: list[str],
        known_marker_levels: dict[str, int],
        is_merged_row: bool,
    ) -> tuple[bool, bool, int | None, str | None, str | None]:
        if header_row_index is not None and row_index < header_row_index and row_index == 1:
            return True, False, 1, "sheet_banner", None
        if header_row_index is not None and row_index <= header_row_index:
            return False, False, None, None, None

        marker_match = self._match_heading_marker(title)
        if marker_match is not None:
            marker_family, body = marker_match
            if self._looks_like_heading_body(body):
                level = self._resolve_marker_level(
                    marker_family,
                    current_section=current_section,
                    family_levels=known_marker_levels,
                )
                return False, True, level, marker_family, marker_family

        if is_merged_row and len(title.strip()) <= 40:
            return False, True, 2, "merged_row", None
        return False, False, None, None, None

    def _row_title_candidate(
        self,
        *,
        row_index: int,
        cell_entries: list[tuple[str, int, str]],
        merged_row_titles: dict[int, str] | None = None,
    ) -> tuple[str | None, bool]:
        merged_title = (merged_row_titles or {}).get(row_index)
        if merged_title:
            return merged_title, True
        if len(cell_entries) == 1:
            return cell_entries[0][2], False
        return None, False

    def _sample_rows(self, row_iter_factory, *, max_rows: int = 12) -> list[tuple[int, list[tuple[str, int, str]]]]:
        sampled_rows: list[tuple[int, list[tuple[str, int, str]]]] = []
        for row_index, cell_entries, _proof_refs in row_iter_factory():
            if cell_entries:
                sampled_rows.append((row_index, cell_entries))
            if len(sampled_rows) >= max_rows:
                break
        return sampled_rows

    def _build_row_text(self, cell_entries: list[tuple[str, int, str]]) -> str:
        return " | ".join(f"{coord}={value}" for coord, _column_index, value in cell_entries)

    def _extract_dispimg_id(self, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        match = self._DISPIMG_PATTERN.search(value)
        if match is None:
            return None
        return match.group("image_id")

    def _normalize_zip_member_name(self, name: str) -> str:
        return name.lstrip("/").replace("\\", "/")

    def _read_zip_text(self, package: ZipFile, member_name: str) -> str | None:
        normalized = self._normalize_zip_member_name(member_name).lower()
        for candidate in package.namelist():
            if candidate.lower() == normalized:
                return package.read(candidate).decode("utf-8", errors="replace")
        return None

    def _resolve_zip_target(self, source_part: str, target: str) -> str:
        normalized_source = self._normalize_zip_member_name(source_part)
        normalized_target = self._normalize_zip_member_name(target)
        if target.startswith("/"):
            return normalized_target
        return posixpath.normpath(posixpath.join(posixpath.dirname(normalized_source), normalized_target))

    def _relationships_part_name(self, source_part: str) -> str:
        normalized_source = self._normalize_zip_member_name(source_part)
        directory = posixpath.dirname(normalized_source)
        filename = posixpath.basename(normalized_source)
        rels_name = f"{filename}.rels"
        if directory:
            return posixpath.join(directory, "_rels", rels_name)
        return posixpath.join("_rels", rels_name)

    def _parse_relationship_targets(self, xml_text: str | None) -> dict[str, str]:
        if not xml_text:
            return {}
        root = ET.fromstring(xml_text)
        relationships: dict[str, str] = {}
        for relationship in root.findall(f"{{{self._PACKAGE_REL_NS}}}Relationship"):
            rel_id = relationship.attrib.get("Id")
            target = relationship.attrib.get("Target")
            if not rel_id or not target:
                continue
            relationships[rel_id] = target
        return relationships

    def _merge_row_proof_refs(self, *mappings: dict[int, list[dict[str, object]]]) -> dict[int, list[dict[str, object]]]:
        merged: dict[int, list[dict[str, object]]] = {}
        seen_keys: set[tuple[int, str, str]] = set()
        for mapping in mappings:
            for row_index, refs in mapping.items():
                for ref in refs:
                    anchor_cell = str(ref.get("anchor_cell") or "")
                    proof_id = str(ref.get("proof_id") or "")
                    dedupe_key = (row_index, anchor_cell, proof_id)
                    if dedupe_key in seen_keys:
                        continue
                    seen_keys.add(dedupe_key)
                    merged.setdefault(row_index, []).append(ref)
        return merged

    def _extract_wps_dispimg_sheet_proof_refs(
        self,
        file_path: Path,
        *,
        file_hash: str,
    ) -> dict[str, dict[int, list[dict[str, object]]]]:
        sheet_proof_refs: dict[str, dict[int, list[dict[str, object]]]] = {}
        try:
            with ZipFile(file_path) as package:
                workbook_xml = self._read_zip_text(package, "xl/workbook.xml")
                workbook_rels_xml = self._read_zip_text(package, "xl/_rels/workbook.xml.rels")
                if workbook_xml is None or workbook_rels_xml is None:
                    return {}

                workbook_rels = self._parse_relationship_targets(workbook_rels_xml)
                workbook_root = ET.fromstring(workbook_xml)
                ns = {"main": self._MAIN_NS, "r": self._OFFICE_REL_NS}

                cellimages_part: str | None = None
                for rel_id, target in workbook_rels.items():
                    relationship_target = self._resolve_zip_target("xl/workbook.xml", target)
                    if relationship_target.lower().endswith("cellimages.xml"):
                        cellimages_part = relationship_target
                        break

                image_by_dispimg_id: dict[str, dict[str, object]] = {}
                if cellimages_part is not None:
                    cellimages_xml = self._read_zip_text(package, cellimages_part)
                    cellimages_rels_xml = self._read_zip_text(package, self._relationships_part_name(cellimages_part))
                    cellimages_rels = self._parse_relationship_targets(cellimages_rels_xml)
                    if cellimages_xml is not None:
                        cellimages_root = ET.fromstring(cellimages_xml)
                        for cell_image in cellimages_root.findall(f"{{{self._WPS_CELLIMAGE_NS}}}cellImage"):
                            c_nv_pr = cell_image.find(f".//{{{self._DRAWING_NS}}}cNvPr")
                            blip = cell_image.find(f".//{{{self._DRAWING_MAIN_NS}}}blip")
                            if c_nv_pr is None or blip is None:
                                continue
                            image_id = c_nv_pr.attrib.get("name")
                            rel_id = blip.attrib.get(f"{{{self._OFFICE_REL_NS}}}embed")
                            if not image_id or not rel_id:
                                continue
                            target = cellimages_rels.get(rel_id)
                            image_by_dispimg_id[image_id] = {
                                "rel_id": rel_id,
                                "path": f"/{self._resolve_zip_target(cellimages_part, target)}" if target else None,
                                "description": c_nv_pr.attrib.get("descr"),
                            }

                for sheet_element in workbook_root.findall("main:sheets/main:sheet", ns):
                    sheet_name = sheet_element.attrib.get("name")
                    rel_id = sheet_element.attrib.get(f"{{{self._OFFICE_REL_NS}}}id")
                    if not sheet_name or not rel_id:
                        continue
                    sheet_target = workbook_rels.get(rel_id)
                    if sheet_target is None:
                        continue
                    sheet_part = self._resolve_zip_target("xl/workbook.xml", sheet_target)
                    sheet_xml = self._read_zip_text(package, sheet_part)
                    if sheet_xml is None:
                        continue
                    sheet_root = ET.fromstring(sheet_xml)
                    row_refs: dict[int, list[dict[str, object]]] = {}
                    for cell in sheet_root.findall(".//main:sheetData/main:row/main:c", ns):
                        coordinate = cell.attrib.get("r")
                        if not coordinate:
                            continue
                        formula_text = cell.findtext("main:f", default="", namespaces=ns)
                        value_text = cell.findtext("main:v", default="", namespaces=ns)
                        image_id = self._extract_dispimg_id(formula_text) or self._extract_dispimg_id(value_text)
                        if image_id is None:
                            continue
                        column_letter, row_number = coordinate_from_string(coordinate)
                        row_index = int(row_number)
                        column_index = column_index_from_string(column_letter)
                        image_info = image_by_dispimg_id.get(image_id, {})
                        proof_ref = {
                            "proof_id": md5(
                                f"{file_hash}:excel:wps_dispimg:{sheet_name}:{coordinate}:{image_id}".encode("utf-8")
                            ).hexdigest()[:16],
                            "kind": "image",
                            "source_path": str(file_path),
                            "sheet_name": sheet_name,
                            "row_index": row_index,
                            "column_index": column_index,
                            "anchor_cell": coordinate,
                            "image_id": image_id,
                            "formula": formula_text or value_text,
                            "path": image_info.get("path"),
                            "rel_id": image_info.get("rel_id"),
                            "description": image_info.get("description"),
                            "source": "wps_dispimg",
                        }
                        row_refs.setdefault(row_index, []).append(proof_ref)
                    if row_refs:
                        sheet_proof_refs[sheet_name] = row_refs
        except Exception:
            return {}
        return sheet_proof_refs

    def _resolve_row_category(
        self,
        *,
        cell_entries: list[tuple[str, int, str]],
        category_column_index: int | None,
        current_category: str | None,
    ) -> tuple[str | None, dict[str, object]]:
        if category_column_index is None:
            return current_category, {}

        explicit_category: str | None = None
        for _coordinate, column_index, value in cell_entries:
            if column_index != category_column_index:
                continue
            candidate = value.strip()
            if candidate:
                explicit_category = candidate
                break

        if explicit_category is not None:
            return explicit_category, {"category": explicit_category}
        if current_category is not None:
            return current_category, {"category": current_category, "category_inherited": True}
        return current_category, {}

    def _parse_sheet_rows(
        self,
        *,
        file_hash: str,
        sheet_name: str,
        row_iter_factory,
        blocks: list[DocumentBlock],
        markdown_lines: list[str],
        merged_row_titles: dict[int, str] | None = None,
        sheet_proof_refs: list[dict[str, object]] | None = None,
        header_row_index: int | None = None,
        category_column_index: int | None = None,
        vertical_category_sections: dict[int, dict[str, object]] | None = None,
    ) -> None:
        root_section = [sheet_name]
        root_section_id = self._make_section_id(file_hash=file_hash, section_path=root_section)
        sheet_metadata = {"proof_refs": sheet_proof_refs} if sheet_proof_refs else {}
        blocks.append(
            DocumentBlock(
                block_id=f"{file_hash[:8]}-sheet-{sheet_name}",
                block_type=BlockType.SHEET,
                text=sheet_name,
                section_id=root_section_id,
                section_path=list(root_section),
                location=BlockLocation(sheet_name=sheet_name),
                metadata=sheet_metadata,
            )
        )
        markdown_lines.append(f"# {sheet_name}")

        if header_row_index is None and category_column_index is None:
            sampled_rows = self._sample_rows(row_iter_factory)
            header_row_index, category_column_index = self._detect_header_schema(sampled_rows)

        current_section = list(root_section)
        known_marker_levels: dict[str, int] = {}
        current_category: str | None = None
        current_category_level: int | None = None
        sheet_banner: str | None = None
        previous_rows: list[dict[str, object]] = []
        header_snapshots: list[dict[str, object]] = []

        for row_index, cell_entries, proof_refs in row_iter_factory():
            if not cell_entries and not proof_refs:
                previous_rows = list(header_snapshots) if header_snapshots else []
                continue

            category_section = (vertical_category_sections or {}).get(row_index)
            if category_section is not None:
                category_title = str(category_section["title"]).strip()
                if current_category_level is not None:
                    base_section = current_section[: max(current_category_level - 1, 0)]
                else:
                    base_section = list(current_section)
                current_category = category_title
                current_section = [*base_section, category_title]
                current_category_level = len(base_section) + 1
                category_metadata: dict[str, object] = {
                    "heading_level": current_category_level,
                    "heading_source": "merged_category",
                    "category": category_title,
                    "category_span_start_row": category_section["start_row"],
                    "category_span_end_row": category_section["end_row"],
                }
                if sheet_banner is not None:
                    category_metadata["sheet_banner"] = sheet_banner
                blocks.append(
                    DocumentBlock(
                        block_id=f"{file_hash[:8]}-{sheet_name}-category-{row_index}",
                        block_type=BlockType.HEADING,
                        text=category_title,
                        section_id=self._make_section_id(file_hash=file_hash, section_path=current_section),
                        section_path=list(current_section),
                        location=BlockLocation(sheet_name=sheet_name, row_index=row_index),
                        metadata=category_metadata,
                    )
                )
                markdown_lines.append(f"## {category_title}")

            title, is_merged_row = self._row_title_candidate(
                row_index=row_index,
                cell_entries=cell_entries,
                merged_row_titles=merged_row_titles,
            )
            is_banner = False
            is_heading = False
            level: int | None = None
            heading_source: str | None = None
            marker_family: str | None = None

            if title is not None:
                is_banner, is_heading, level, heading_source, marker_family = self._resolve_heading_row(
                    title=title,
                    row_index=row_index,
                    header_row_index=header_row_index,
                    current_section=current_section,
                    known_marker_levels=known_marker_levels,
                    is_merged_row=is_merged_row,
                )

            if is_banner and title is not None:
                sheet_banner = title.strip()
                metadata: dict[str, object] = {
                    "heading_level": 1,
                    "heading_source": heading_source or "sheet_banner",
                    "sheet_banner": sheet_banner,
                }
                if proof_refs:
                    metadata["proof_refs"] = proof_refs
                blocks.append(
                    DocumentBlock(
                        block_id=f"{file_hash[:8]}-{sheet_name}-{row_index}",
                        block_type=BlockType.HEADING,
                        text=sheet_banner,
                        section_id=root_section_id,
                        section_path=list(root_section),
                        location=BlockLocation(sheet_name=sheet_name, row_index=row_index),
                        metadata=metadata,
                    )
                )
                markdown_lines.append(f"## {sheet_banner}")
                previous_rows = list(header_snapshots) if header_snapshots else []
                continue

            if is_heading and title is not None and level is not None:
                heading_text = title.strip()
                current_section = current_section[: max(level - 1, 0)] + [heading_text]
                if current_category_level is not None and len(current_section) < current_category_level:
                    current_category_level = None
                    current_category = None
                metadata = {
                    "heading_level": level,
                    "heading_source": heading_source or "merged_row",
                }
                if marker_family is not None:
                    metadata["heading_family"] = marker_family
                if sheet_banner is not None:
                    metadata["sheet_banner"] = sheet_banner
                if proof_refs:
                    metadata["proof_refs"] = proof_refs
                blocks.append(
                    DocumentBlock(
                        block_id=f"{file_hash[:8]}-{sheet_name}-{row_index}",
                        block_type=BlockType.HEADING,
                        text=heading_text,
                        section_id=self._make_section_id(file_hash=file_hash, section_path=current_section),
                        section_path=list(current_section),
                        location=BlockLocation(sheet_name=sheet_name, row_index=row_index),
                        metadata=metadata,
                    )
                )
                markdown_lines.append(f"{'#' * min(level, 6)} {heading_text}")
                previous_rows = list(header_snapshots) if header_snapshots else []
                continue

            extra_metadata: dict[str, object] = {}
            if sheet_banner is not None:
                extra_metadata["sheet_banner"] = sheet_banner
            if header_row_index is not None:
                extra_metadata["header_row_index"] = header_row_index
                if row_index == header_row_index:
                    extra_metadata["is_header_row"] = True
            if category_column_index is not None:
                extra_metadata["category_column_index"] = category_column_index
            if header_row_index is None or row_index > header_row_index:
                current_category, category_metadata = self._resolve_row_category(
                    cell_entries=cell_entries,
                    category_column_index=category_column_index,
                    current_category=current_category,
                )
                extra_metadata.update(category_metadata)

            metadata_previous_rows = previous_rows
            if header_row_index is not None and row_index > header_row_index and header_snapshots:
                metadata_previous_rows = header_snapshots

            metadata, snapshot = build_tabular_row_metadata(
                row_index=row_index,
                cell_entries=cell_entries,
                previous_rows=metadata_previous_rows,
                proof_refs=proof_refs,
                extra_metadata=extra_metadata,
            )
            text = self._build_row_text(cell_entries)
            blocks.append(
                DocumentBlock(
                    block_id=f"{file_hash[:8]}-{sheet_name}-{row_index}",
                    block_type=BlockType.TABLE_ROW,
                    text=text,
                    section_id=self._make_section_id(file_hash=file_hash, section_path=current_section),
                    section_path=list(current_section),
                    location=BlockLocation(sheet_name=sheet_name, row_index=row_index),
                    metadata=metadata,
                )
            )
            markdown_lines.append(f"- {text or '[proof:image]'}")

            if not cell_entries:
                continue
            if header_row_index is not None and row_index <= header_row_index:
                header_snapshots.append(snapshot)
                previous_rows = list(header_snapshots)
            elif header_row_index is None:
                previous_rows.append(snapshot)
            else:
                previous_rows = list(header_snapshots)

    def _extract_openpyxl_sheet_proof_refs(self, sheet, *, file_hash: str, source_path: str):
        row_proof_refs: dict[int, list[dict[str, object]]] = {}
        sheet_proof_refs: list[dict[str, object]] = []
        for image_index, image in enumerate(getattr(sheet, "_images", [])):
            anchor = getattr(image, "anchor", None)
            anchor_from = getattr(anchor, "_from", None)
            row_index = anchor_from.row + 1 if anchor_from is not None else None
            column_index = anchor_from.col + 1 if anchor_from is not None else None
            anchor_cell = None
            if row_index is not None and column_index is not None:
                anchor_cell = f"{get_column_letter(column_index)}{row_index}"
            proof_ref = {
                "proof_id": md5(
                    f"{file_hash}:excel:{sheet.title}:{row_index}:{column_index}:{image_index}".encode("utf-8")
                ).hexdigest()[:16],
                "kind": "image",
                "source_path": source_path,
                "sheet_name": sheet.title,
                "row_index": row_index,
                "column_index": column_index,
                "anchor_cell": anchor_cell,
                "image_index": image_index,
                "path": getattr(image, "path", None),
            }
            if row_index is not None:
                row_proof_refs.setdefault(row_index, []).append(proof_ref)
            else:
                sheet_proof_refs.append(proof_ref)
        return row_proof_refs, sheet_proof_refs

    def parse(self, path: str | Path) -> DocumentIR:
        file_path = Path(path)
        suffix = file_path.suffix.lower()
        if suffix in {".xlsx", ".xlsm"}:
            return self._parse_openpyxl(file_path)
        if suffix == ".xls":
            return self._parse_xls(file_path)
        if suffix == ".xlsb":
            return self._parse_xlsb(file_path)
        raise ValueError(f"Unsupported Excel format: {file_path.suffix}")

    def _parse_openpyxl(self, file_path: Path) -> DocumentIR:
        workbook = openpyxl.load_workbook(file_path, data_only=True)
        file_hash = compute_sha256(file_path)
        blocks: list[DocumentBlock] = []
        markdown_lines: list[str] = []
        warnings: list[str] = []
        wps_dispimg_proof_refs = self._extract_wps_dispimg_sheet_proof_refs(file_path, file_hash=file_hash)
        for sheet in workbook.worksheets:
            drawing_row_proof_refs, sheet_proof_refs = self._extract_openpyxl_sheet_proof_refs(
                sheet,
                file_hash=file_hash,
                source_path=str(file_path),
            )
            row_proof_refs = self._merge_row_proof_refs(
                drawing_row_proof_refs,
                wps_dispimg_proof_refs.get(sheet.title, {}),
            )
            merged_row_titles = self._build_openpyxl_merged_row_titles(sheet)

            def sample_row_iter_factory():
                for row_index, row in enumerate(self._iter_openpyxl_rows(sheet), start=1):
                    cell_entries: list[tuple[str, int, str]] = []
                    for cell in row:
                        if cell.value in (None, ""):
                            continue
                        dispimg_id = self._extract_dispimg_id(cell.value)
                        if dispimg_id is not None:
                            continue
                        cell_entries.append((cell.coordinate, cell.column, str(cell.value).strip()))
                        if (
                            self.settings.max_non_empty_cells_per_row is not None
                            and len(cell_entries) >= self.settings.max_non_empty_cells_per_row
                        ):
                            break
                    yield row_index, cell_entries, row_proof_refs.get(row_index, [])

            sampled_rows = self._sample_rows(sample_row_iter_factory)
            header_row_index, category_column_index = self._detect_header_schema(sampled_rows)
            vertical_category_sections = self._build_openpyxl_vertical_category_sections(
                sheet,
                category_column_index=category_column_index,
                header_row_index=header_row_index,
            )

            def row_iter_factory():
                for row_index, row in enumerate(self._iter_openpyxl_rows(sheet), start=1):
                    cell_entries: list[tuple[str, int, str]] = []
                    for cell in row:
                        if cell.value in (None, ""):
                            continue
                        dispimg_id = self._extract_dispimg_id(cell.value)
                        if dispimg_id is not None:
                            continue
                        cell_entries.append((cell.coordinate, cell.column, str(cell.value).strip()))
                        if (
                            self.settings.max_non_empty_cells_per_row is not None
                            and len(cell_entries) >= self.settings.max_non_empty_cells_per_row
                        ):
                            break
                    yield row_index, cell_entries, row_proof_refs.get(row_index, [])

            self._parse_sheet_rows(
                file_hash=file_hash,
                sheet_name=sheet.title,
                row_iter_factory=row_iter_factory,
                blocks=blocks,
                markdown_lines=markdown_lines,
                merged_row_titles=merged_row_titles,
                sheet_proof_refs=sheet_proof_refs,
                header_row_index=header_row_index,
                category_column_index=category_column_index,
                vertical_category_sections=vertical_category_sections,
            )
        return DocumentIR(
            document_id=file_hash[:12],
            file_name=file_path.name,
            doc_type="excel",
            source_path=str(file_path),
            sheet_names=workbook.sheetnames,
            markdown_snapshot="\n".join(markdown_lines),
            blocks=blocks,
            parse_trace=ParseTrace(parser_name="excel_openpyxl_parser", warnings=warnings),
        )

    def _parse_xls(self, file_path: Path) -> DocumentIR:
        workbook = xlrd.open_workbook(file_path)
        file_hash = compute_sha256(file_path)
        blocks: list[DocumentBlock] = []
        markdown_lines: list[str] = []
        warnings: list[str] = []
        for sheet in workbook.sheets():
            def row_iter_factory():
                for zero_based_row_index in self._iter_xls_row_indexes(sheet):
                    row_index = zero_based_row_index + 1
                    cell_entries: list[tuple[str, int, str]] = []
                    max_columns = sheet.ncols if self.settings.max_non_empty_cells_per_row is None else min(
                        sheet.ncols, self.settings.max_non_empty_cells_per_row
                    )
                    for col_index in range(max_columns):
                        value = str(sheet.cell_value(zero_based_row_index, col_index)).strip()
                        if not value:
                            continue
                        cell_entries.append((f"R{row_index}C{col_index + 1}", col_index + 1, value))
                    yield row_index, cell_entries, []

            self._parse_sheet_rows(
                file_hash=file_hash,
                sheet_name=sheet.name,
                row_iter_factory=row_iter_factory,
                blocks=blocks,
                markdown_lines=markdown_lines,
            )
        return DocumentIR(
            document_id=file_hash[:12],
            file_name=file_path.name,
            doc_type="excel",
            source_path=str(file_path),
            sheet_names=workbook.sheet_names(),
            markdown_snapshot="\n".join(markdown_lines),
            blocks=blocks,
            parse_trace=ParseTrace(parser_name="excel_xls_parser", warnings=warnings),
        )

    def _parse_xlsb(self, file_path: Path) -> DocumentIR:
        file_hash = compute_sha256(file_path)
        blocks: list[DocumentBlock] = []
        markdown_lines: list[str] = []
        sheet_names: list[str] = []
        warnings: list[str] = []
        with open_xlsb(file_path) as workbook:
            for sheet_name in workbook.sheets:
                sheet_names.append(sheet_name)
                def row_iter_factory():
                    with workbook.get_sheet(sheet_name) as sheet:
                        for row_index, row in self._iter_xlsb_rows(sheet):
                            cell_entries: list[tuple[str, int, str]] = []
                            visible_cells = (
                                row
                                if self.settings.max_non_empty_cells_per_row is None
                                else row[: self.settings.max_non_empty_cells_per_row]
                            )
                            for cell in visible_cells:
                                value = getattr(cell, "v", None)
                                if value in (None, ""):
                                    continue
                                cell_entries.append((f"R{row_index}C{cell.c + 1}", cell.c + 1, str(value).strip()))
                            yield row_index, cell_entries, []

                self._parse_sheet_rows(
                    file_hash=file_hash,
                    sheet_name=sheet_name,
                    row_iter_factory=row_iter_factory,
                    blocks=blocks,
                    markdown_lines=markdown_lines,
                )
        return DocumentIR(
            document_id=file_hash[:12],
            file_name=file_path.name,
            doc_type="excel",
            source_path=str(file_path),
            sheet_names=sheet_names,
            markdown_snapshot="\n".join(markdown_lines),
            blocks=blocks,
            parse_trace=ParseTrace(parser_name="excel_xlsb_parser", warnings=warnings),
        )
