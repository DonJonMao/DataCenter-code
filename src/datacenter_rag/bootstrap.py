from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from datacenter_rag.config import AppSettings, load_settings
from datacenter_rag.document_ir.models import DocumentIR
from datacenter_rag.exemplars.repository import ExemplarRepository
from datacenter_rag.fact_builder.builder import RuleBasedFactBuilder
from datacenter_rag.form_understanding.mapper import SlotMapper
from datacenter_rag.ingestion.scanner import scan_paths
from datacenter_rag.knowledge_base_build.models import BuiltKnowledgeBase
from datacenter_rag.llm.providers import HeuristicReranker, ModelGateway, build_model_gateway
from datacenter_rag.ontology.loaders import load_entities, load_glossary_terms, load_slot_policies
from datacenter_rag.parsers.factory import ParserFactory
from datacenter_rag.retrieval.embeddings import EmbeddingService
from datacenter_rag.retrieval.store import InMemoryKnowledgeBase
from datacenter_rag.retrieval.vector_store import SupportsVectorStore, build_vector_store
from datacenter_rag.retrieval.vector_store import SQLiteVectorStore
from datacenter_rag.section_ner_string.models import SectionIndexArtifact
from datacenter_rag.storage.database import DatabaseManager
from datacenter_rag.storage.repository import PersistenceRepository
from datacenter_rag.validation.rules import RuleValidator


@dataclass
class AppContainer:
    settings: AppSettings
    parser_factory: ParserFactory
    slot_mapper: SlotMapper
    validator: RuleValidator
    fact_builder: RuleBasedFactBuilder
    model_gateway: ModelGateway
    exemplar_repository: ExemplarRepository
    seed_knowledge_base: InMemoryKnowledgeBase
    vector_store: SupportsVectorStore
    db: DatabaseManager
    repository: PersistenceRepository


def _dedupe_paths(paths: Iterable[Path]) -> list[Path]:
    deduped: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        normalized = path.expanduser().resolve(strict=False)
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(path)
    return deduped


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.expanduser().resolve(strict=False).relative_to(root.expanduser().resolve(strict=False))
        return True
    except ValueError:
        return False


def _resolve_runtime_knowledge_paths(
    knowledge_base_dir: Path,
    knowledge_paths: Iterable[str | Path] | None = None,
) -> list[Path]:
    if not knowledge_paths:
        return [knowledge_base_dir]

    candidate_paths = [Path(path).expanduser() for path in knowledge_paths]
    normalized_root = knowledge_base_dir.expanduser().resolve(strict=False)
    normalized_candidates = [path.resolve(strict=False) for path in candidate_paths]

    if any(candidate == normalized_root for candidate in normalized_candidates):
        return _dedupe_paths(candidate_paths)

    has_scoped_knowledge_path = any(_is_relative_to(path, knowledge_base_dir) for path in candidate_paths)
    if not has_scoped_knowledge_path or not knowledge_base_dir.exists():
        return _dedupe_paths(candidate_paths)

    shared_files = sorted(item for item in knowledge_base_dir.iterdir() if item.is_file())
    return _dedupe_paths([*candidate_paths, *shared_files])


def build_container(config_path: str | Path | None = None) -> AppContainer:
    settings = load_settings(config_path)
    entities = load_entities(settings.paths.entity_seed_path)
    slot_policies = load_slot_policies(settings.paths.slot_seed_path)
    glossary_terms = load_glossary_terms(settings.paths.glossary_seed_path)
    exemplars = ExemplarRepository.from_yaml(settings.paths.exemplar_seed_path)
    seed_kb = InMemoryKnowledgeBase(
        entities=entities,
        slot_policies=slot_policies,
        glossary_terms=glossary_terms,
    )
    db = DatabaseManager(settings.database)
    if settings.database.auto_create_tables:
        db.init_db()
    repository = PersistenceRepository(db)
    repository.upsert_entities(entities)
    repository.upsert_slot_policies(slot_policies)
    repository.upsert_glossary_terms(glossary_terms)
    return AppContainer(
        settings=settings,
        parser_factory=ParserFactory(settings.parsers),
        slot_mapper=SlotMapper(slot_policies=slot_policies, glossary_terms=glossary_terms),
        validator=RuleValidator(settings.validation),
        fact_builder=RuleBasedFactBuilder(slot_policies=slot_policies, entities=entities),
        model_gateway=build_model_gateway(settings.providers),
        exemplar_repository=exemplars,
        seed_knowledge_base=seed_kb,
        vector_store=build_vector_store(settings.vector_store),
        db=db,
        repository=repository,
    )


def build_runtime_knowledge_base(
    container: AppContainer,
    knowledge_paths: Iterable[str | Path] | None = None,
) -> InMemoryKnowledgeBase:
    runtime_kb = container.seed_knowledge_base.clone()
    heuristic_reranker = HeuristicReranker()

    def rerank_documents(query: str, documents: list[str]) -> list[tuple[int, float]]:
        try:
            ranked = container.model_gateway.reranker.rerank(query, documents)
        except Exception:
            ranked = heuristic_reranker.rerank(query, documents)
        return [
            (item.index, item.score)
            for item in ranked
            if 0 <= item.index < len(documents)
        ]

    runtime_kb.configure_vector_retrieval(
        section_store=build_vector_store(container.settings.vector_store),
        block_store=build_vector_store(container.settings.vector_store),
        embed_texts=EmbeddingService(
            container.model_gateway.embedding,
            fallback_dim=container.settings.vector_store.dim,
        ).embed,
        rerank_documents=rerank_documents,
    )
    candidate_paths = _resolve_runtime_knowledge_paths(
        container.settings.paths.knowledge_base_dir,
        knowledge_paths,
    )
    source_documents = scan_paths(candidate_paths)
    container.repository.upsert_source_documents(source_documents)
    for source_document in source_documents:
        document_ir = container.parser_factory.parse(source_document.file_path)
        fact_bundle = container.fact_builder.build(document_ir)
        runtime_kb.add_document(document_ir)
        runtime_kb.add_fact_bundle(fact_bundle)
        container.repository.upsert_fact_bundle(document_ir.document_id, fact_bundle)
    return runtime_kb


def build_persisted_knowledge_base_from_manifest(
    container: AppContainer,
    manifest_path: str | Path,
) -> InMemoryKnowledgeBase:
    runtime_kb = container.seed_knowledge_base.clone()
    heuristic_reranker = HeuristicReranker()

    def rerank_documents(query: str, documents: list[str]) -> list[tuple[int, float]]:
        try:
            ranked = container.model_gateway.reranker.rerank(query, documents)
        except Exception:
            ranked = heuristic_reranker.rerank(query, documents)
        return [
            (item.index, item.score)
            for item in ranked
            if 0 <= item.index < len(documents)
        ]

    manifest = BuiltKnowledgeBase.model_validate_json(Path(manifest_path).read_text(encoding="utf-8"))
    runtime_kb.configure_vector_retrieval(
        section_store=SQLiteVectorStore(
            manifest.vector_db_path,
            collection_name=manifest.section_collection_name,
        ),
        block_store=SQLiteVectorStore(
            manifest.vector_db_path,
            collection_name=manifest.block_collection_name,
        ),
        embed_texts=EmbeddingService(
            container.model_gateway.embedding,
            fallback_dim=container.settings.vector_store.dim,
        ).embed,
        rerank_documents=rerank_documents,
    )
    assert runtime_kb.vector_index is not None
    for mapping in manifest.documents:
        document = DocumentIR.model_validate_json(Path(mapping.original_document_ir_path).read_text(encoding="utf-8"))
        section_artifact = SectionIndexArtifact.model_validate_json(
            Path(mapping.section_artifact_path).read_text(encoding="utf-8")
        )
        runtime_kb.documents[document.document_id] = document
        runtime_kb.vector_index.load_document_with_section_artifact(document, section_artifact)
    return runtime_kb
