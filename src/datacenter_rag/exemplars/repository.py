from __future__ import annotations

from pathlib import Path

from datacenter_rag.ontology.loaders import load_exemplar_cases
from datacenter_rag.ontology.models import ExemplarCase


class ExemplarRepository:
    def __init__(self, exemplars: list[ExemplarCase]) -> None:
        self.exemplars = exemplars

    @classmethod
    def from_yaml(cls, path: str | Path) -> "ExemplarRepository":
        return cls(load_exemplar_cases(path))

    def list_for_slot(self, slot_code: str) -> list[ExemplarCase]:
        return [item for item in self.exemplars if item.slot_code == slot_code]
