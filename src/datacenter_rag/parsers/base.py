from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from datacenter_rag.document_ir.models import DocumentIR


class BaseParser(ABC):
    @abstractmethod
    def parse(self, path: str | Path) -> DocumentIR:
        raise NotImplementedError
