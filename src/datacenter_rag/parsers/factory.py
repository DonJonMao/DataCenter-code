from __future__ import annotations

from pathlib import Path

from datacenter_rag.config import ParserSettings
from datacenter_rag.document_ir.models import DocumentIR
from datacenter_rag.parsers.docx import DocxParser
from datacenter_rag.parsers.excel import ExcelParser


class ParserFactory:
    def __init__(self, settings: ParserSettings) -> None:
        self.docx_parser = DocxParser(settings)
        self.excel_parser = ExcelParser(settings)

    def parse(self, path: str | Path) -> DocumentIR:
        file_path = Path(path)
        suffix = file_path.suffix.lower()
        if suffix == ".docx":
            return self.docx_parser.parse(file_path)
        if suffix in {".xlsx", ".xls", ".xlsm", ".xlsb"}:
            return self.excel_parser.parse(file_path)
        raise ValueError(f"No parser available for file: {file_path}")
