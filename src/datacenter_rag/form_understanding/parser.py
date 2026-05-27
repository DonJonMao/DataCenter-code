from __future__ import annotations

from pathlib import Path
import re

import openpyxl

from datacenter_rag.form_understanding.models import FormField, FormTemplate
from datacenter_rag.utils.files import compute_sha256


HEADER_KEYWORDS = {"实际情况", "待填写", "填写内容", "填写", "结果", "应答"}
STRONG_TARGET_HEADER_KEYWORDS = {
    "机房信息",
    "实际信息",
    "实际情况",
    "待填写",
    "填写内容",
    "应答",
    "答案",
    "是否满足",
}
NON_TARGET_HEADER_KEYWORDS = {
    "说明",
    "标准",
    "示例",
    "样例",
    "参考",
    "证明材料",
    "附件",
    "备注",
}
LABEL_HEADER_EXCLUDE_KEYWORDS = {"序号", *NON_TARGET_HEADER_KEYWORDS, "答案", "应答", "结果"}
QUERY_CONTEXT_MAX_COLUMN = 4
_SITE_BUILDING_RE = re.compile(r"(?P<site>西咸|西安|城东|咸阳|宝鸡|渭南)?\s*(?P<building>\d+)号楼")


class FormInspector:
    def inspect(self, path: str | Path) -> FormTemplate:
        file_path = Path(path)
        workbook = openpyxl.load_workbook(file_path)
        fields: list[FormField] = []
        form_scope_hints = self._derive_form_scope_hints(file_path)
        for sheet in workbook.worksheets:
            target_column, header_row_index, header_values = self._detect_target_column(sheet)
            for row_index, row in enumerate(sheet.iter_rows(), start=1):
                values = [cell.value for cell in row]
                if all(value in (None, "") for value in values):
                    continue
                field = self._row_to_field(
                    sheet.title,
                    row_index,
                    row,
                    target_column,
                    header_row_index,
                    header_values,
                    form_scope_hints,
                )
                if field is not None:
                    fields.append(field)
        return FormTemplate(
            template_id=compute_sha256(file_path)[:12],
            file_name=file_path.name,
            file_path=str(file_path),
            sheet_names=workbook.sheetnames,
            fields=fields,
        )

    def _detect_target_column(
        self,
        sheet: openpyxl.worksheet.worksheet.Worksheet,
    ) -> tuple[int | None, int | None, dict[int, str]]:
        best_score = 0
        best_column: int | None = None
        best_row_index: int | None = None
        header_values: dict[int, str] = {}
        for row_index, row in enumerate(sheet.iter_rows(min_row=1, max_row=20), start=1):
            row_values: dict[int, str] = {}
            for cell in row:
                value = str(cell.value).strip() if cell.value is not None else ""
                if not value:
                    continue
                row_values[cell.column] = value
                score = self._score_target_header(value)
                if score > best_score or (score == best_score and best_column is not None and cell.column > best_column):
                    best_score = score
                    best_column = cell.column
                    best_row_index = row_index
                    header_values = row_values.copy()
            if best_row_index == row_index and row_values:
                header_values = row_values.copy()
        return best_column, best_row_index, header_values

    def _row_to_field(
        self,
        sheet_name: str,
        row_index: int,
        row: tuple[openpyxl.cell.cell.Cell, ...],
        target_column: int | None,
        header_row_index: int | None,
        header_values: dict[int, str],
        form_scope_hints: list[str],
    ) -> FormField | None:
        text_cells = []
        for cell in row:
            value = "" if cell.value is None else str(cell.value).strip()
            if value:
                text_cells.append((cell.column, value))
        if not text_cells:
            return None

        if target_column is not None:
            if header_row_index is not None and row_index <= header_row_index:
                return None
            target_cell = row[target_column - 1]
            if target_cell.value not in (None, ""):
                return None
            label_parts = [
                value
                for column, value in text_cells
                if self._is_label_cell(column, value, target_column, header_values)
            ]
            if not label_parts:
                return None
            display_name = " / ".join(label_parts).strip()
            if not display_name or display_name in HEADER_KEYWORDS:
                return None
            return FormField(
                field_id=f"{sheet_name}-{target_cell.coordinate}",
                sheet_name=sheet_name,
                cell_coordinate=target_cell.coordinate,
                display_name=display_name,
                row_index=row_index,
                row_context=self._build_row_context(text_cells),
                metadata={"query_scope_hints": list(form_scope_hints)} if form_scope_hints else {},
                required="必选" in display_name or "必填" in display_name,
            )

        for index, cell in enumerate(row):
            if cell.value in (None, ""):
                left_texts = [
                    str(item.value).strip()
                    for item in row[:index]
                    if item.value not in (None, "") and len(str(item.value).strip()) > 1
                ]
                if not left_texts:
                    continue
                display_name = " / ".join(left_texts[:2])
                return FormField(
                    field_id=f"{sheet_name}-{cell.coordinate}",
                    sheet_name=sheet_name,
                    cell_coordinate=cell.coordinate,
                    display_name=display_name,
                    row_index=row_index,
                    row_context=left_texts[:QUERY_CONTEXT_MAX_COLUMN],
                    metadata={"query_scope_hints": list(form_scope_hints)} if form_scope_hints else {},
                )
        return None

    def _build_row_context(self, text_cells: list[tuple[int, str]]) -> list[str]:
        return [value for column, value in text_cells if column <= QUERY_CONTEXT_MAX_COLUMN]

    def _derive_form_scope_hints(self, file_path: Path) -> list[str]:
        match = _SITE_BUILDING_RE.search(file_path.stem)
        if match is None:
            return []
        building = f"{match.group('building')}号楼"
        site = (match.group("site") or "").strip()
        hints: list[str] = []
        if site:
            hints.extend([f"{site}{building}", f"{site} {building}"])
        hints.extend([building, f"{match.group('building')}#"])
        deduped: list[str] = []
        seen: set[str] = set()
        for hint in hints:
            normalized = hint.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            deduped.append(normalized)
        return deduped

    def _score_target_header(self, value: str) -> int:
        normalized = value.strip()
        if not normalized:
            return 0
        score = 0
        if normalized in STRONG_TARGET_HEADER_KEYWORDS:
            score += 12
        for keyword in STRONG_TARGET_HEADER_KEYWORDS:
            if keyword != normalized and keyword in normalized:
                score += 6
        if "填写" in normalized:
            score += 2
        for keyword in NON_TARGET_HEADER_KEYWORDS:
            if keyword in normalized:
                score -= 8
        return score

    def _is_label_cell(
        self,
        column: int,
        value: str,
        target_column: int,
        header_values: dict[int, str],
    ) -> bool:
        if column >= target_column or value.isdigit() or len(value) <= 1:
            return False
        header_value = header_values.get(column, "").strip()
        if header_value and any(keyword in header_value for keyword in LABEL_HEADER_EXCLUDE_KEYWORDS):
            return False
        return True
