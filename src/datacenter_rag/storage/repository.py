from __future__ import annotations

import json

from sqlmodel import select

from datacenter_rag.fact_builder.models import FactBundle
from datacenter_rag.filling_engine.models import FillRun
from datacenter_rag.ingestion.models import SourceDocument
from datacenter_rag.ontology.models import Entity, GlossaryTerm, SlotPolicy
from datacenter_rag.storage.database import DatabaseManager
from datacenter_rag.storage.models import (
    CanonicalFactRecord,
    EntityRecord,
    FillRunRecord,
    GlossaryTermRecord,
    SlotPolicyRecord,
    SourceDocumentRecord,
)


def _json_dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


class PersistenceRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def upsert_source_documents(self, documents: list[SourceDocument]) -> None:
        with self.db.session() as session:
            for document in documents:
                session.merge(SourceDocumentRecord(id=document.document_id, **document.model_dump(exclude={"document_id"})))
            session.commit()

    def upsert_entities(self, entities: list[Entity]) -> None:
        with self.db.session() as session:
            for entity in entities:
                session.merge(
                    EntityRecord(
                        entity_id=entity.entity_id,
                        entity_type=entity.entity_type,
                        canonical_name=entity.canonical_name,
                        aliases_json=_json_dump(entity.aliases),
                        parent_entity_id=entity.parent_entity_id,
                        status=entity.status,
                        source_documents_json=_json_dump(entity.source_documents),
                        notes=entity.notes,
                    )
                )
            session.commit()

    def upsert_slot_policies(self, policies: list[SlotPolicy]) -> None:
        with self.db.session() as session:
            for policy in policies:
                session.merge(
                    SlotPolicyRecord(
                        slot_code=policy.slot_code,
                        display_name=policy.display_name,
                        aliases_json=_json_dump(policy.aliases),
                        value_type=str(policy.value_type),
                        default_scope_level=policy.default_scope_level,
                        allow_inheritance=policy.allow_inheritance,
                        auto_fill_strategy=policy.auto_fill_strategy,
                        risk_level=policy.risk_level,
                    )
                )
            session.commit()

    def upsert_glossary_terms(self, terms: list[GlossaryTerm]) -> None:
        with self.db.session() as session:
            for term in terms:
                session.merge(
                    GlossaryTermRecord(
                        term=term.term,
                        normalized_term=term.normalized_term,
                        term_type=term.term_type,
                        definition=term.definition,
                        aliases_json=_json_dump(term.aliases),
                        related_slot_codes_json=_json_dump(term.related_slot_codes),
                        status=term.status,
                    )
                )
            session.commit()

    def upsert_fact_bundle(self, document_id: str, bundle: FactBundle) -> None:
        with self.db.session() as session:
            for fact in bundle.facts:
                session.merge(
                    CanonicalFactRecord(
                        fact_id=fact.fact_id,
                        document_id=document_id,
                        slot_code=fact.slot_code,
                        entity_id=fact.entity_id,
                        scope_level=fact.scope_level,
                        scope_status=fact.scope_status.value,
                        scope_confidence=fact.scope_confidence,
                        candidate_entity_ids_json=_json_dump(fact.candidate_entity_ids),
                        scope_reason=fact.scope_reason,
                        value_type=fact.value_type,
                        value_json=_json_dump(fact.value),
                        unit=fact.unit,
                        normalized_value_json=_json_dump(fact.normalized_value),
                        raw_value=fact.raw_value,
                        confidence=fact.confidence,
                        evidence_ids_json=_json_dump(fact.evidence_ids),
                        extraction_method=fact.extraction_method,
                    )
                )
            session.commit()

    def upsert_fill_run(self, fill_run: FillRun) -> None:
        with self.db.session() as session:
            session.merge(
                FillRunRecord(
                    run_id=fill_run.run_id,
                    template_id=fill_run.template_id,
                    form_path=fill_run.form_path,
                    summary_json=_json_dump(fill_run.summary),
                    patches_json=_json_dump(fill_run.model_dump(mode="json")["patches"]),
                )
            )
            session.commit()

    def stats(self) -> dict[str, int]:
        with self.db.session() as session:
            return {
                "source_documents": len(session.exec(select(SourceDocumentRecord)).all()),
                "entities": len(session.exec(select(EntityRecord)).all()),
                "slot_policies": len(session.exec(select(SlotPolicyRecord)).all()),
                "glossary_terms": len(session.exec(select(GlossaryTermRecord)).all()),
                "canonical_facts": len(session.exec(select(CanonicalFactRecord)).all()),
                "fill_runs": len(session.exec(select(FillRunRecord)).all()),
            }
