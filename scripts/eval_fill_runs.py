from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import openpyxl

from datacenter_rag.evaluation.workbook_compare import WorkbookComparisonReport, compare_workbooks


@dataclass
class RunSpec:
    label: str
    predicted_form_path: Path
    predicted_json_path: Path


def _parse_run(value: str) -> RunSpec:
    try:
        label, predicted_form_path, predicted_json_path = value.split("|", 2)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Run spec must use 'label|predicted_form_path|predicted_json_path'."
        ) from exc
    return RunSpec(
        label=label.strip(),
        predicted_form_path=Path(predicted_form_path).expanduser(),
        predicted_json_path=Path(predicted_json_path).expanduser(),
    )


def _load_patch_map(path: Path) -> dict[str, dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {patch["field_id"]: patch for patch in payload.get("patches", [])}


def _append_extension(prefix: Path, extension: str) -> Path:
    return prefix.parent / f"{prefix.name}{extension}"


def _compute_metrics(report: WorkbookComparisonReport, patch_map: dict[str, dict]) -> dict[str, int]:
    non_empty_predictions = sum(1 for entry in report.entries if str(entry.predicted_value).strip())
    non_empty_exact_matches = sum(
        1 for entry in report.entries if str(entry.predicted_value).strip() and entry.matches
    )
    empty_but_expected_nonempty = sum(
        1
        for entry in report.entries
        if not str(entry.predicted_value).strip() and str(entry.expected_value).strip()
    )
    empty_and_expected_empty = sum(
        1
        for entry in report.entries
        if not str(entry.predicted_value).strip() and not str(entry.expected_value).strip()
    )
    status_counts = Counter(str(patch.get("status", "")) for patch in patch_map.values())
    return {
        "total_fields": report.total_fields,
        "exact_matches": report.exact_matches,
        "mismatches": report.mismatches,
        "non_empty_predictions": non_empty_predictions,
        "non_empty_exact_matches": non_empty_exact_matches,
        "empty_but_expected_nonempty": empty_but_expected_nonempty,
        "empty_and_expected_empty": empty_and_expected_empty,
        "auto_filled": status_counts.get("auto_filled", 0),
        "review_required": status_counts.get("review_required", 0),
        "rejected": status_counts.get("rejected", 0),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare multiple fill runs at dataset level.")
    parser.add_argument("--template-form-path", required=True)
    parser.add_argument("--answer-form-path", required=True)
    parser.add_argument("--output-prefix", required=True, help="Prefix without extension for xlsx/json outputs.")
    parser.add_argument(
        "--run",
        action="append",
        required=True,
        type=_parse_run,
        help="Run spec: label|predicted_form_path|predicted_json_path",
    )
    args = parser.parse_args()

    template_form_path = Path(args.template_form_path).expanduser()
    answer_form_path = Path(args.answer_form_path).expanduser()
    output_prefix = Path(args.output_prefix).expanduser()
    output_prefix.parent.mkdir(parents=True, exist_ok=True)

    run_reports: list[tuple[RunSpec, WorkbookComparisonReport, dict[str, dict], dict[str, int]]] = []
    for run in args.run:
        report = compare_workbooks(
            template_form_path=template_form_path,
            predicted_form_path=run.predicted_form_path,
            answer_form_path=answer_form_path,
        )
        patch_map = _load_patch_map(run.predicted_json_path)
        metrics = _compute_metrics(report, patch_map)
        run_reports.append((run, report, patch_map, metrics))

    workbook = openpyxl.Workbook()
    metrics_sheet = workbook.active
    metrics_sheet.title = "metrics"
    metrics_sheet.append(
        [
            "label",
            "total_fields",
            "exact_matches",
            "mismatches",
            "non_empty_predictions",
            "non_empty_exact_matches",
            "empty_but_expected_nonempty",
            "empty_and_expected_empty",
            "auto_filled",
            "review_required",
            "rejected",
        ]
    )
    for run, _report, _patch_map, metrics in run_reports:
        metrics_sheet.append(
            [
                run.label,
                metrics["total_fields"],
                metrics["exact_matches"],
                metrics["mismatches"],
                metrics["non_empty_predictions"],
                metrics["non_empty_exact_matches"],
                metrics["empty_but_expected_nonempty"],
                metrics["empty_and_expected_empty"],
                metrics["auto_filled"],
                metrics["review_required"],
                metrics["rejected"],
            ]
        )

    details_sheet = workbook.create_sheet("field_details")
    header = ["field_id", "sheet_name", "cell_coordinate", "question", "expected_value"]
    for run, _report, _patch_map, _metrics in run_reports:
        header.extend([f"{run.label}_status", f"{run.label}_value", f"{run.label}_exact"])
    details_sheet.append(header)

    reference_report = run_reports[0][1]
    for entry in reference_report.entries:
        row = [
            entry.field_id,
            entry.sheet_name,
            entry.cell_coordinate,
            entry.question,
            entry.expected_value,
        ]
        for _run, report, patch_map, _metrics in run_reports:
            report_entry = next(item for item in report.entries if item.field_id == entry.field_id)
            patch = patch_map.get(entry.field_id, {})
            row.extend(
                [
                    patch.get("status", ""),
                    report_entry.predicted_value,
                    "Y" if report_entry.matches else "",
                ]
            )
        details_sheet.append(row)

    output_xlsx_path = _append_extension(output_prefix, ".xlsx")
    workbook.save(output_xlsx_path)

    summary_payload = {
        "template_form_path": str(template_form_path),
        "answer_form_path": str(answer_form_path),
        "runs": [
            {
                "label": run.label,
                "predicted_form_path": str(run.predicted_form_path),
                "predicted_json_path": str(run.predicted_json_path),
                "metrics": metrics,
            }
            for run, _report, _patch_map, metrics in run_reports
        ],
        "output_workbook_path": str(output_xlsx_path),
    }
    output_json_path = _append_extension(output_prefix, ".json")
    output_json_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
