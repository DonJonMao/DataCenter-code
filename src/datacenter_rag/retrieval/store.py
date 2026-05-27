from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

from datacenter_rag.config import RetrievalSettings
from datacenter_rag.document_ir.models import BlockLocation, BlockType, DocumentIR
from datacenter_rag.fact_builder.models import CanonicalFact, FactBundle
from datacenter_rag.ontology.models import Entity, GlossaryTerm, SlotPolicy
from datacenter_rag.retrieval.models import BlockRecord, RetrievedBlock
from datacenter_rag.retrieval.vector_retriever import VectorRetrievalIndex
from datacenter_rag.retrieval.vector_store import SupportsVectorStore
from datacenter_rag.utils.text import similarity


@dataclass
class RetrievedFact:
    fact: CanonicalFact
    score: float


class InMemoryKnowledgeBase:
    def __init__(
        self,
        entities: list[Entity],
        slot_policies: list[SlotPolicy],
        glossary_terms: list[GlossaryTerm],
    ) -> None:
        self.entities = {item.entity_id: item for item in entities}
        self.slot_policies = {item.slot_code: item for item in slot_policies}
        self.glossary_terms = glossary_terms
        self.documents: dict[str, DocumentIR] = {}
        self.facts: list[CanonicalFact] = []
        self.evidences = {}
        self.facts_by_block_id: dict[str, list[CanonicalFact]] = defaultdict(list)
        self.vector_index: VectorRetrievalIndex | None = None

    def clone(self) -> "InMemoryKnowledgeBase":
        cloned = InMemoryKnowledgeBase(
            entities=[item.model_copy(deep=True) for item in self.entities.values()],
            slot_policies=[item.model_copy(deep=True) for item in self.slot_policies.values()],
            glossary_terms=[item.model_copy(deep=True) for item in self.glossary_terms],
        )
        return cloned

    def configure_vector_retrieval(
        self,
        *,
        section_store: SupportsVectorStore,
        block_store: SupportsVectorStore,
        embed_texts: Callable[[list[str]], list[list[float]]],
        rerank_documents: Callable[[str, list[str]], list[tuple[int, float]]] | None = None,
    ) -> None:
        self.vector_index = VectorRetrievalIndex(
            section_store=section_store,
            block_store=block_store,
            embed_texts=embed_texts,
            rerank_documents=rerank_documents,
        )

    def add_document(self, document: DocumentIR) -> None:
        self.documents[document.document_id] = document
        if self.vector_index is not None:
            self.vector_index.index_document(document)

    def add_fact_bundle(self, bundle: FactBundle) -> None:
        for evidence in bundle.evidences:
            self.evidences[evidence.evidence_id] = evidence
        self.facts.extend(bundle.facts)
        for fact in bundle.facts:
            for evidence_id in fact.evidence_ids:
                evidence = self.evidences.get(evidence_id)
                if evidence is None or evidence.block_id is None:
                    continue
                self.facts_by_block_id[evidence.block_id].append(fact)

    def ancestors(self, entity_id: str | None) -> list[str]:
        if not entity_id:
            return []
        lineage = []
        cursor = entity_id
        while cursor:
            lineage.append(cursor)
            cursor = self.entities.get(cursor).parent_entity_id if cursor in self.entities else None
        return lineage

    def retrieve_facts(
        self,
        slot_code: str,
        query: str,
        entity_id: str | None,
        retrieval_settings: RetrievalSettings,
    ) -> list[RetrievedFact]:
        policy = self.slot_policies.get(slot_code)
        slot_text = " ".join([policy.display_name, *policy.aliases]) if policy else slot_code
        ancestry = set(self.ancestors(entity_id))
        retrieved: list[RetrievedFact] = []
        for fact in self.facts:
            if fact.slot_code != slot_code:
                continue
            lexical_score = max(similarity(query, slot_text), similarity(query, fact.raw_value))
            confidence_score = fact.confidence
            entity_boost = 0.0
            if entity_id and fact.entity_id == entity_id:
                entity_boost = 0.2
            elif ancestry and fact.entity_id in ancestry:
                entity_boost = 0.1
            elif entity_id and fact.entity_id is None:
                entity_boost = -0.05
            final_score = (
                lexical_score * retrieval_settings.lexical_weight
                + confidence_score * retrieval_settings.confidence_weight
                + entity_boost
            )
            retrieved.append(RetrievedFact(fact=fact, score=final_score))
        return sorted(retrieved, key=lambda item: item.score, reverse=True)[: retrieval_settings.top_k]

    def retrieve_blocks(
        self,
        query: str,
        retrieval_settings: RetrievalSettings,
    ) -> list[RetrievedBlock]:
        if self.vector_index is None:
            return []
        top_section_k = getattr(retrieval_settings, "section_top_k", max(retrieval_settings.top_k, 3))
        section_beam_width = getattr(retrieval_settings, "section_beam_width", 3)
        top_block_k = getattr(retrieval_settings, "block_top_k", retrieval_settings.top_k)
        return self.vector_index.retrieve(
            query,
            top_section_k=top_section_k,
            top_block_k=top_block_k,
            section_beam_width=section_beam_width,
        )

    def retrieve_blocks_multi(
        self,
        queries: list[str],
        retrieval_settings: RetrievalSettings,
        *,
        per_query_block_k: int | None = None,
        neighbor_window: int = 1,
        neighbor_limit: int | None = None,
        final_rerank_query: str | None = None,
        final_top_k: int | None = None,
    ) -> list[RetrievedBlock]:
        if self.vector_index is None:
            return []
        cleaned_queries: list[str] = []
        seen_queries: set[str] = set()
        for query in queries:
            normalized = query.strip()
            if not normalized or normalized in seen_queries:
                continue
            seen_queries.add(normalized)
            cleaned_queries.append(normalized)
        if not cleaned_queries:
            return []

        top_section_k = getattr(retrieval_settings, "section_top_k", max(retrieval_settings.top_k, 3))
        top_block_k = getattr(retrieval_settings, "block_top_k", retrieval_settings.top_k)
        candidate_limit = per_query_block_k or top_block_k

        merged_by_block_id: dict[str, RetrievedBlock] = {}
        query_counts: dict[str, int] = defaultdict(int)
        score_totals: dict[str, float] = defaultdict(float)

        def merge_hit(hit: RetrievedBlock, *, count_occurrence: bool = True) -> None:
            block_id = hit.record.block_id
            if count_occurrence:
                query_counts[block_id] += 1
                score_totals[block_id] += hit.score
            existing = merged_by_block_id.get(block_id)
            if existing is None or hit.score > existing.score:
                merged_by_block_id[block_id] = hit

        for query in cleaned_queries:
            hits = self.vector_index.retrieve(
                query,
                top_section_k=top_section_k,
                top_block_k=candidate_limit,
                section_beam_width=getattr(retrieval_settings, "section_beam_width", 3),
            )
            for hit in hits:
                merge_hit(hit)

        initial_hits: list[RetrievedBlock] = []
        for block_id, best_hit in merged_by_block_id.items():
            occurrences = query_counts.get(block_id, 1)
            repetition_bonus = min(0.12, 0.03 * max(0, occurrences - 1))
            consensus_bonus = min(0.06, score_totals.get(block_id, best_hit.score) * 0.02)
            initial_hits.append(
                RetrievedBlock(
                    record=best_hit.record,
                    score=best_hit.score + repetition_bonus + consensus_bonus,
                    block_score=best_hit.block_score,
                    section_score=best_hit.section_score,
                    rerank_score=best_hit.rerank_score,
                    matched_query=best_hit.matched_query,
                    query_occurrences=occurrences,
                    is_neighbor_expanded=best_hit.is_neighbor_expanded,
                    expansion_source_block_id=best_hit.expansion_source_block_id,
                )
            )
        initial_hits.sort(key=lambda item: item.score, reverse=True)

        extra_limit = neighbor_limit if neighbor_limit is not None else max(2, top_block_k // 2)
        expanded_hits = self.vector_index.expand_neighbors(
            initial_hits[:top_block_k],
            window=neighbor_window,
            max_extra=extra_limit,
        )
        for hit in expanded_hits:
            merge_hit(hit, count_occurrence=False)

        final_hits: list[RetrievedBlock] = []
        for block_id, best_hit in merged_by_block_id.items():
            occurrences = query_counts.get(block_id, 1)
            repetition_bonus = min(0.12, 0.03 * max(0, occurrences - 1))
            consensus_bonus = min(0.06, score_totals.get(block_id, best_hit.score) * 0.02)
            expansion_penalty = 0.02 if best_hit.is_neighbor_expanded else 0.0
            final_hits.append(
                RetrievedBlock(
                    record=best_hit.record,
                    score=max(0.0, best_hit.score + repetition_bonus + consensus_bonus - expansion_penalty),
                    block_score=best_hit.block_score,
                    section_score=best_hit.section_score,
                    rerank_score=best_hit.rerank_score,
                    matched_query=best_hit.matched_query,
                    query_occurrences=occurrences,
                    is_neighbor_expanded=best_hit.is_neighbor_expanded,
                    expansion_source_block_id=best_hit.expansion_source_block_id,
                )
            )
        final_hits.sort(key=lambda item: item.score, reverse=True)
        result_limit = final_top_k or top_block_k
        if final_rerank_query and self.vector_index is not None:
            final_hits = self.vector_index.rerank_merged_blocks(
                final_rerank_query,
                final_hits,
            )
        return final_hits[:result_limit]

    def rerank_blocks(
        self,
        query: str,
        block_hits: list[RetrievedBlock],
        *,
        top_k: int | None = None,
    ) -> list[RetrievedBlock]:
        if not block_hits:
            return []
        reranked = (
            self.vector_index.rerank_merged_blocks(query, block_hits)
            if self.vector_index is not None
            else block_hits
        )
        if top_k is None:
            return reranked
        return reranked[:top_k]

    def build_section_context_hits(
        self,
        block_hits: list[RetrievedBlock],
        *,
        top_section_k: int = 3,
        max_chars_per_section: int = 5000,
    ) -> list[RetrievedBlock]:
        if self.vector_index is None or not block_hits:
            return list(block_hits[:top_section_k])

        best_hit_by_section_id: dict[str, RetrievedBlock] = {}
        for hit in block_hits:
            section_id = hit.record.section_id
            if not section_id or section_id not in self.vector_index.sections:
                continue
            existing = best_hit_by_section_id.get(section_id)
            candidate_score = max(hit.score, hit.section_score)
            if existing is None or candidate_score > max(existing.score, existing.section_score):
                best_hit_by_section_id[section_id] = hit

        ranked_section_hits = sorted(
            best_hit_by_section_id.values(),
            key=lambda item: max(item.score, item.section_score),
            reverse=True,
        )[:top_section_k]
        if not ranked_section_hits:
            return list(block_hits[:top_section_k])

        context_hits: list[RetrievedBlock] = []
        for seed_hit in ranked_section_hits:
            section_record = self.vector_index.sections.get(seed_hit.record.section_id)
            if section_record is None:
                continue
            block_records = [
                self.vector_index.blocks[block_id]
                for block_id in section_record.block_ids
                if block_id in self.vector_index.blocks
            ]
            block_records.sort(key=lambda item: item.order_index)
            context_text = self._render_section_context(section_record, block_records, max_chars=max_chars_per_section)
            if not context_text:
                continue
            first_record = next((item for item in block_records if item.text.strip()), None)
            context_hits.append(
                RetrievedBlock(
                    record=BlockRecord(
                        block_id=f"{section_record.section_id}::section_context",
                        document_id=section_record.document_id,
                        file_name=section_record.file_name,
                        section_id=section_record.section_id,
                        section_path=list(section_record.section_path),
                        block_type=BlockType.PARAGRAPH,
                        text=context_text,
                        location=(
                            first_record.location.model_copy(deep=True)
                            if first_record is not None
                            else BlockLocation()
                        ),
                        metadata={
                            **section_record.metadata,
                            "section_context": True,
                            "section_title": section_record.title,
                            "source_block_ids": [item.block_id for item in block_records],
                        },
                        search_text=context_text,
                        order_index=first_record.order_index if first_record is not None else 0,
                    ),
                    score=max(seed_hit.score, seed_hit.section_score),
                    block_score=seed_hit.block_score,
                    section_score=max(seed_hit.score, seed_hit.section_score),
                    rerank_score=seed_hit.rerank_score,
                    matched_query=seed_hit.matched_query,
                    query_occurrences=seed_hit.query_occurrences,
                    is_neighbor_expanded=False,
                    expansion_source_block_id=None,
                )
            )
        return context_hits or list(block_hits[:top_section_k])

    def _render_section_context(
        self,
        section_record,
        block_records: list[BlockRecord],
        *,
        max_chars: int,
    ) -> str:
        title = " > ".join(section_record.section_path) or section_record.title
        parts: list[str] = [f"【Section】{title}"]
        current_length = len(parts[0])
        for block in block_records:
            text = block.text.strip()
            if not text or block.block_type == BlockType.SHEET:
                continue
            if block.block_type == BlockType.HEADING:
                rendered = f"【标题】{text}"
            else:
                rendered = text
            projected = current_length + 1 + len(rendered)
            if projected > max_chars and len(parts) > 1:
                break
            parts.append(rendered[: max(0, max_chars - current_length - 1)])
            current_length = len("\n".join(parts))
            if current_length >= max_chars:
                break
        return "\n".join(part for part in parts if part).strip()

    def retrieve_facts_from_blocks(
        self,
        slot_code: str,
        query: str,
        entity_id: str | None,
        retrieval_settings: RetrievalSettings,
        block_hits: list[RetrievedBlock],
    ) -> list[RetrievedFact]:
        policy = self.slot_policies.get(slot_code)
        slot_text = " ".join([policy.display_name, *policy.aliases]) if policy else slot_code
        ancestry = set(self.ancestors(entity_id))
        block_score_by_fact_id: dict[str, float] = {}
        fact_by_id: dict[str, CanonicalFact] = {}

        for block_hit in block_hits:
            for fact in self.facts_by_block_id.get(block_hit.record.block_id, []):
                if fact.slot_code != slot_code:
                    continue
                block_score_by_fact_id[fact.fact_id] = max(
                    block_score_by_fact_id.get(fact.fact_id, 0.0),
                    block_hit.score,
                )
                fact_by_id[fact.fact_id] = fact

        retrieved: list[RetrievedFact] = []
        for fact_id, fact in fact_by_id.items():
            lexical_score = max(similarity(query, slot_text), similarity(query, fact.raw_value))
            block_score = block_score_by_fact_id.get(fact_id, 0.0)
            entity_boost = 0.0
            if entity_id and fact.entity_id == entity_id:
                entity_boost = 0.15
            elif ancestry and fact.entity_id in ancestry:
                entity_boost = 0.08
            elif entity_id and fact.entity_id is None:
                entity_boost = -0.05
            final_score = block_score * 0.65 + fact.confidence * 0.25 + lexical_score * 0.10 + entity_boost
            retrieved.append(RetrievedFact(fact=fact, score=final_score))
        retrieved.sort(key=lambda item: item.score, reverse=True)
        top_k = getattr(retrieval_settings, "block_top_k", retrieval_settings.top_k)
        return retrieved[:top_k]

    def build_block_evidence(self, hit: RetrievedBlock) -> dict:
        document = self.documents.get(hit.record.document_id)
        metadata = dict(hit.record.metadata)
        metadata.update(
            {
                "section_id": hit.record.section_id,
                "section_path": list(hit.record.section_path),
                "block_type": hit.record.block_type.value,
                "retrieval_score": hit.score,
                "block_score": hit.block_score,
                "section_score": hit.section_score,
                "rerank_score": hit.rerank_score,
                "matched_query": hit.matched_query,
                "query_occurrences": hit.query_occurrences,
                "is_neighbor_expanded": hit.is_neighbor_expanded,
                "expansion_source_block_id": hit.expansion_source_block_id,
            }
        )
        return {
            "document_id": hit.record.document_id,
            "block_id": hit.record.block_id,
            "quote": hit.record.text,
            "locator": {
                "file_path": document.source_path if document is not None else "",
                "sheet": hit.record.location.sheet_name,
                "row": hit.record.location.row_index,
                "paragraph_index": hit.record.location.paragraph_index,
            },
            "metadata": metadata,
        }
