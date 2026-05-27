from __future__ import annotations

from pathlib import Path

import openpyxl
from pydantic import BaseModel, Field

from datacenter_rag.form_understanding.parser import FormInspector


def _normalize_cell_value(value: object) -> str:
    if value is None:
        return ""
    return str(value).replace("\r", "\n").strip()


class WorkbookComparisonEntry(BaseModel):
    field_id: str
    sheet_name: str
    cell_coordinate: str
    question: str
    predicted_value: str = ""
    expected_value: str = ""
    matches: bool


class WorkbookComparisonReport(BaseModel):
    template_form_path: str
    predicted_form_path: str
    answer_form_path: str
    total_fields: int
    exact_matches: int
    mismatches: int
    entries: list[WorkbookComparisonEntry] = Field(default_factory=list)


def compare_workbooks(
    template_form_path: str | Path,
    predicted_form_path: str | Path,
    answer_form_path: str | Path,
) -> WorkbookComparisonReport:
    template_path = Path(template_form_path)
    predicted_path = Path(predicted_form_path)
    answer_path = Path(answer_form_path)

    template = FormInspector().inspect(template_path)
    predicted_workbook = openpyxl.load_workbook(predicted_path, data_only=True)
    answer_workbook = openpyxl.load_workbook(answer_path, data_only=True)

    entries: list[WorkbookComparisonEntry] = []
    for field in template.fields:
        predicted_sheet = predicted_workbook[field.sheet_name]
        answer_sheet = answer_workbook[field.sheet_name]
        predicted_value = _normalize_cell_value(predicted_sheet[field.cell_coordinate].value)
        expected_value = _normalize_cell_value(answer_sheet[field.cell_coordinate].value)
        entries.append(
            WorkbookComparisonEntry(
                field_id=field.field_id,
                sheet_name=field.sheet_name,
                cell_coordinate=field.cell_coordinate,
                question=field.display_name,
                predicted_value=predicted_value,
                expected_value=expected_value,
                matches=predicted_value == expected_value,
            )
        )

    exact_matches = sum(item.matches for item in entries)
    return WorkbookComparisonReport(
        template_form_path=str(template_path),
        predicted_form_path=str(predicted_path),
        answer_form_path=str(answer_path),
        total_fields=len(entries),
        exact_matches=exact_matches,
        mismatches=len(entries) - exact_matches,
        entries=entries,
    )
