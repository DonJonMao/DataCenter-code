from __future__ import annotations

from typing import Any


CellEntry = tuple[str, int, str]
RowSnapshot = dict[str, Any]


def build_tabular_row_metadata(
    *,
    row_index: int,
    cell_entries: list[CellEntry],
    previous_rows: list[RowSnapshot],
    proof_refs: list[dict[str, Any]] | None = None,
    extra_metadata: dict[str, Any] | None = None,
    header_lookback: int = 8,
    max_header_labels_per_cell: int = 3,
) -> tuple[dict[str, Any], RowSnapshot]:
    cells = {coordinate: value for coordinate, _column_index, value in cell_entries}
    values_by_col = {column_index: value for _coordinate, column_index, value in cell_entries}

    metadata = dict(extra_metadata or {})
    metadata["cells"] = cells

    if cells:
        metadata["row_header"] = next(iter(cells.values()))

    recent_rows = previous_rows[-header_lookback:]
    used_header_rows: dict[int, dict[str, str]] = {}
    column_headers: dict[str, list[str]] = {}

    for coordinate, column_index, _value in cell_entries:
        labels: list[str] = []
        for previous_row in reversed(recent_rows):
            header_value = previous_row["values_by_col"].get(column_index)
            if not header_value or header_value in labels:
                continue
            labels.insert(0, header_value)
            used_header_rows[previous_row["row_index"]] = previous_row["cells"]
            if len(labels) >= max_header_labels_per_cell:
                break
        if labels:
            column_headers[coordinate] = labels

    if column_headers:
        metadata["column_headers"] = column_headers
    if used_header_rows:
        metadata["header_rows"] = [
            {"row_index": header_row_index, "cells": used_header_rows[header_row_index]}
            for header_row_index in sorted(used_header_rows)
        ]
    if proof_refs:
        metadata["proof_refs"] = proof_refs

    snapshot = {
        "row_index": row_index,
        "cells": cells,
        "values_by_col": values_by_col,
    }
    return metadata, snapshot
