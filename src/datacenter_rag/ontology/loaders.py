from __future__ import annotations

from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel

from datacenter_rag.ontology.models import Entity, ExemplarCase, GlossaryTerm, SlotPolicy

ModelType = TypeVar("ModelType", bound=BaseModel)


def _load_yaml_models(path: str | Path, model_type: type[ModelType]) -> list[ModelType]:
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or []
    return [model_type.model_validate(item) for item in payload]


def load_entities(path: str | Path) -> list[Entity]:
    return _load_yaml_models(path, Entity)


def load_slot_policies(path: str | Path) -> list[SlotPolicy]:
    return _load_yaml_models(path, SlotPolicy)


def load_glossary_terms(path: str | Path) -> list[GlossaryTerm]:
    return _load_yaml_models(path, GlossaryTerm)


def load_exemplar_cases(path: str | Path) -> list[ExemplarCase]:
    return _load_yaml_models(path, ExemplarCase)
