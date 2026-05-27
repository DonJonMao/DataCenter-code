from __future__ import annotations

import json
from pathlib import Path

from datacenter_rag.document_ir.models import DocumentIR
from datacenter_rag.ingestion.scanner import scan_paths
from datacenter_rag.knowledge_base_build.models import (
    BuiltKnowledgeBase,
    KnowledgeBuildSummary,
    KnowledgeDocumentMapping,
)
from datacenter_rag.knowledge_base_build.scope import resolve_knowledge_buckets
from datacenter_rag.llm.providers import SupportsLLM
from datacenter_rag.parsers.factory import ParserFactory
from datacenter_rag.retrieval.vector_retriever import VectorRetrievalIndex
from datacenter_rag.retrieval.vector_store import SQLiteVectorStore
from datacenter_rag.section_ner_string.builder import SectionNERStringPipeline
from datacenter_rag.section_ner_string.document_ir import build_section_index_document
from datacenter_rag.section_ner_string.models import SectionIndexArtifact


class KnowledgeBaseBuildPipeline:
    def __init__(
        self,
        *,
        parser_factory: ParserFactory,
        llm_client: SupportsLLM,
        llm_model: str,
        embed_texts,
        knowledge_root: str | Path,
        output_dir: str | Path,
    ) -> None:
        self.parser_factory = parser_factory
        self.embed_texts = embed_texts
        self.knowledge_root = Path(knowledge_root).expanduser()
        self.output_dir = Path(output_dir).expanduser()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.documents_dir = self.output_dir / "documents"
        self.original_dir = self.documents_dir / "original"
        self.section_index_dir = self.documents_dir / "section_index"
        self.section_artifact_dir = self.output_dir / "section_ner_string"
        for directory in (self.original_dir, self.section_index_dir, self.section_artifact_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.section_pipeline = SectionNERStringPipeline(
            parser_factory=parser_factory,
            llm_client=llm_client,
            llm_model=llm_model,
            output_dir=self.section_artifact_dir,
        )

    def build_paths(self, paths: list[str | Path], *, force: bool = False) -> KnowledgeBuildSummary:
        source_documents = scan_paths(paths)
        source_paths = [document.file_path for document in source_documents]
        buckets = resolve_knowledge_buckets(source_paths, knowledge_root=self.knowledge_root)

        parsed_documents: dict[str, DocumentIR] = {}
        section_artifacts: dict[str, SectionIndexArtifact] = {}
        section_index_paths: dict[str, str] = {}
        errors: list[dict[str, str]] = []

        for source_document in source_documents:
            try:
                parsed = self.parser_factory.parse(source_document.file_path)
                parsed_documents[parsed.source_path] = parsed
                self._write_document_ir(
                    parsed,
                    self.original_dir / f"{parsed.document_id}.original.document_ir.json",
                )
                artifact = self.section_pipeline.build_document(parsed, force=force)
                section_artifacts[parsed.document_id] = artifact
                section_index_document = build_section_index_document(parsed, artifact)
                section_index_path = (
                    self.section_index_dir / f"{section_index_document.document_id}.section_index.document_ir.json"
                )
                self._write_document_ir(section_index_document, section_index_path)
                section_index_paths[parsed.document_id] = str(section_index_path)
            except Exception as exc:
                errors.append(
                    {
                        "stage": "document_build",
                        "file_name": source_document.file_name,
                        "source_path": source_document.file_path,
                        "error": str(exc),
                    }
                )

        built_bases: list[BuiltKnowledgeBase] = []
        for bucket in buckets:
            valid_scoped_paths = [path for path in bucket.source_paths if path in parsed_documents]
            if bucket.source_paths and not valid_scoped_paths:
                errors.append(
                    {
                        "stage": "knowledge_base_build",
                        "knowledge_base_name": bucket.knowledge_base_name,
                        "error": "No valid scoped documents were available for this knowledge base.",
                    }
                )
                continue
            knowledge_base_dir = self.output_dir / bucket.knowledge_base_id
            knowledge_base_dir.mkdir(parents=True, exist_ok=True)
            vector_db_path = knowledge_base_dir / "vectors.sqlite3"
            section_collection = f"{bucket.knowledge_base_id}__sections"
            block_collection = f"{bucket.knowledge_base_id}__blocks"
            section_store = SQLiteVectorStore(vector_db_path, collection_name=section_collection)
            block_store = SQLiteVectorStore(vector_db_path, collection_name=block_collection)
            section_store.clear()
            block_store.clear()
            vector_index = VectorRetrievalIndex(
                section_store=section_store,
                block_store=block_store,
                embed_texts=self.embed_texts,
            )

            document_mappings: list[KnowledgeDocumentMapping] = []
            all_bucket_paths = [
                *bucket.global_paths,
                *bucket.shared_paths,
                *valid_scoped_paths,
            ]
            for source_path in dict.fromkeys(all_bucket_paths):
                if source_path not in parsed_documents:
                    continue
                document = parsed_documents[source_path]
                if document.document_id not in section_artifacts:
                    continue
                artifact = section_artifacts[document.document_id]
                vector_index.index_document_with_section_artifact(document, artifact)
                document_mappings.append(
                    KnowledgeDocumentMapping(
                        document_id=document.document_id,
                        file_name=document.file_name,
                        source_path=document.source_path,
                        role=self._document_role(source_path, bucket),
                        original_document_ir_path=str(
                            self.original_dir / f"{document.document_id}.original.document_ir.json"
                        ),
                        section_artifact_path=str(
                            self.section_artifact_dir / f"{document.document_id}.section_ner_string.json"
                        ),
                        section_index_document_ir_path=section_index_paths[document.document_id],
                    )
                )

            manifest = BuiltKnowledgeBase(
                knowledge_base_id=bucket.knowledge_base_id,
                knowledge_base_name=bucket.knowledge_base_name,
                site_name=bucket.site_name,
                building_name=bucket.building_name,
                vector_db_path=str(vector_db_path),
                section_collection_name=section_collection,
                block_collection_name=block_collection,
                manifest_path=str(knowledge_base_dir / "manifest.json"),
                documents=document_mappings,
            )
            self._write_json(knowledge_base_dir / "manifest.json", manifest.model_dump(mode="json"))
            built_bases.append(manifest)

        summary = KnowledgeBuildSummary(
            output_dir=str(self.output_dir),
            document_count=len(source_documents),
            knowledge_base_count=len(built_bases),
            section_artifact_count=len(section_artifacts),
            knowledge_bases=built_bases,
            errors=errors,
        )
        self._write_json(self.output_dir / "build_summary.json", summary.model_dump(mode="json"))
        return summary

    def _write_document_ir(self, document: DocumentIR, output_path: Path) -> None:
        self._write_json(output_path, document.model_dump(mode="json"))

    def _write_json(self, output_path: Path, payload: object) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _document_role(self, source_path: str, bucket) -> str:
        if source_path in bucket.global_paths:
            return "global_shared"
        if source_path in bucket.shared_paths:
            return "site_shared"
        return "scoped"
