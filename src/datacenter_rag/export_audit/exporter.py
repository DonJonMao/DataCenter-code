from __future__ import annotations

import json
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from datacenter_rag.filling_engine.models import FillRun, PatchStatus


class Exporter:
    _REVIEW_FILL = PatternFill(fill_type="solid", fgColor="FFF2CC")
    _REVIEW_FONT = Font(color="C00000")
    _DETAIL_HEADERS = ("答案", "置信度", "原文本", "出处")

    def _should_write_patch(self, patch) -> bool:
        return patch.value is not None and patch.status in {
            PatchStatus.AUTO_FILLED,
            PatchStatus.REVIEW_REQUIRED,
        }

    def _format_quotes(self, patch) -> str:
        quotes: list[str] = []
        seen: set[str] = set()
        for evidence in patch.source_evidence:
            quote = str(evidence.get("quote") or "").strip()
            if not quote or quote in seen:
                continue
            seen.add(quote)
            quotes.append(quote)
        return "\n\n".join(quotes)

    def _format_sources(self, patch) -> str:
        sources: list[str] = []
        seen: set[str] = set()
        for evidence in patch.source_evidence:
            locator = evidence.get("locator") or {}
            metadata = evidence.get("metadata") or {}
            path = str(locator.get("file_path") or "").strip()
            sheet = str(locator.get("sheet") or "").strip()
            row = locator.get("row")
            paragraph = locator.get("paragraph_index")
            section_path = metadata.get("section_path") or []
            location_parts = [part for part in [path, " / ".join(section_path), sheet] if part]
            if row not in (None, ""):
                location_parts.append(f"row={row}")
            if paragraph not in (None, ""):
                location_parts.append(f"paragraph={paragraph}")
            source = " | ".join(str(part) for part in location_parts if str(part).strip())
            if not source or source in seen:
                continue
            seen.add(source)
            sources.append(source)
        return "\n".join(sources)

    def _set_review_style(self, cell) -> None:
        cell.fill = self._REVIEW_FILL
        cell.font = self._REVIEW_FONT

    def _find_detail_start_column(self, sheet) -> int:
        start_column_index = sheet.max_column + 1
        while any(isinstance(sheet.cell(row=1, column=start_column_index + offset), MergedCell) for offset in range(len(self._DETAIL_HEADERS))):
            start_column_index += len(self._DETAIL_HEADERS)
        return start_column_index

    def _write_detail_columns(self, sheet, patch, *, start_column_index: int) -> None:
        row_index = int("".join(char for char in patch.cell_coordinate if char.isdigit()))
        detail_values = [
            patch.value,
            patch.confidence,
            self._format_quotes(patch),
            self._format_sources(patch),
        ]
        for offset, (header, value) in enumerate(zip(self._DETAIL_HEADERS, detail_values)):
            column_index = start_column_index + offset
            header_cell = sheet.cell(row=1, column=column_index)
            if not header_cell.value:
                header_cell.value = header
            detail_cell = sheet.cell(row=row_index, column=column_index)
            detail_cell.value = value
            if patch.status == PatchStatus.REVIEW_REQUIRED:
                self._set_review_style(detail_cell)

    def apply_patches(self, template_path: str | Path, fill_run: FillRun, output_path: str | Path) -> Path:
        workbook = openpyxl.load_workbook(template_path)
        detail_start_columns: dict[str, int] = {}
        for patch in fill_run.patches:
            if not self._should_write_patch(patch):
                continue
            sheet = workbook[patch.sheet_name]
            cell = sheet[patch.cell_coordinate]
            cell.value = patch.value
            if patch.sheet_name not in detail_start_columns:
                detail_start_columns[patch.sheet_name] = self._find_detail_start_column(sheet)
            self._write_detail_columns(
                sheet,
                patch,
                start_column_index=detail_start_columns[patch.sheet_name],
            )
            if patch.status == PatchStatus.REVIEW_REQUIRED:
                self._set_review_style(cell)
                comment_lines = ["待人工复核"]
                if patch.review_reason:
                    comment_lines.append(patch.review_reason)
                cell.comment = Comment("\n".join(comment_lines), "datacenter-rag")

        audit_sheet_name = "自动填写说明"
        if audit_sheet_name in workbook.sheetnames:
            del workbook[audit_sheet_name]
        audit_sheet = workbook.create_sheet(audit_sheet_name)
        audit_sheet.append(
            [
                "field_id",
                "sheet",
                "cell",
                "slot_code",
                "status",
                "value",
                "confidence",
                "original_text",
                "source",
                "review_reason",
            ]
        )
        for patch in fill_run.patches:
            audit_sheet.append(
                [
                    patch.field_id,
                    patch.sheet_name,
                    patch.cell_coordinate,
                    patch.slot_code,
                    patch.status.value,
                    patch.value,
                    patch.confidence,
                    self._format_quotes(patch),
                    self._format_sources(patch),
                    patch.review_reason,
                ]
            )

        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(destination)
        return destination

    def write_sidecar_json(self, fill_run: FillRun, output_path: str | Path) -> Path:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(fill_run.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return destination
