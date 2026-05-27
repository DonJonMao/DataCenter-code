from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import md5
from typing import Callable

from datacenter_rag.document_ir.models import BlockType, DocumentBlock, DocumentIR
from datacenter_rag.retrieval.models import BlockRecord, RetrievedBlock, RetrievedSection, SectionRecord
from datacenter_rag.section_ner_string.models import SectionIndexArtifact, SectionIndexEntry
from datacenter_rag.retrieval.vector_store import SupportsVectorStore
from datacenter_rag.utils.text import normalize_text, similarity

RerankDocuments = Callable[[str, list[str]], list[tuple[int, float]]]


@dataclass
class SectionSearchCandidate:
    section_id: str
    score: float
    parent_section_id: str | None = None
    depth: int = 0


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped


def _stringify_header_rows(header_rows: object) -> list[str]:
    if not isinstance(header_rows, list):
        return []
    lines: list[str] = []
    for row in header_rows:
        if not isinstance(row, dict):
            continue
        cells = row.get("cells")
        if not isinstance(cells, dict):
            continue
        values = [str(value).strip() for value in cells.values() if str(value).strip()]
        if values:
            lines.append(" | ".join(values))
    return lines


def _normalize_rerank_scores(ranked_items: list[tuple[int, float]]) -> dict[int, float]:
    if not ranked_items:
        return {}
    raw_scores = [score for _index, score in ranked_items]
    minimum = min(raw_scores)
    maximum = max(raw_scores)
    if maximum - minimum > 1e-9:
        return {
            index: (score - minimum) / (maximum - minimum)
            for index, score in ranked_items
        }
    if len(ranked_items) == 1:
        return {ranked_items[0][0]: 1.0}
    denominator = len(ranked_items) - 1
    return {
        index: 1.0 - position / denominator
        for position, (index, _score) in enumerate(ranked_items)
    }


def build_block_search_text(document: DocumentIR, block: DocumentBlock) -> str:
    metadata = block.metadata or {}
    sheet_banner = str(metadata.get("sheet_banner", "")).strip()
    category = str(metadata.get("category", "")).strip()
    parts: list[str] = [
        document.file_name,
        f"文档标题: {sheet_banner}" if sheet_banner else "",
        block.location.sheet_name or "",
        " / ".join(block.section_path),
        f"分类: {category}" if category else "",
        str(metadata.get("row_header", "")).strip(),
        " ".join(
            header
            for headers in metadata.get("column_headers", {}).values()
            if isinstance(headers, list)
            for header in headers
            if str(header).strip()
        )
        if isinstance(metadata.get("column_headers"), dict)
        else "",
        " ".join(_stringify_header_rows(metadata.get("header_rows"))),
        block.text,
    ]
    return "\n".join(_dedupe_preserve_order([part for part in parts if part]))


def _derive_section_title(document: DocumentIR, block: DocumentBlock) -> str:
    if block.section_path:
        return block.section_path[-1]
    if block.location.sheet_name:
        return block.location.sheet_name
    return document.file_name


def _derive_section_id(document: DocumentIR, block: DocumentBlock) -> str:
    section_key = " > ".join(block.section_path) if block.section_path else (block.location.sheet_name or "__root__")
    return md5(f"{document.document_id}:{section_key}".encode("utf-8")).hexdigest()[:16]


def _build_section_search_text(record: SectionRecord, block_records: list[BlockRecord], *, max_chars: int = 4000) -> str:
    parts = [record.file_name, " / ".join(record.section_path), record.title]
    parts.extend(block.search_text for block in block_records)
    text = "\n".join(_dedupe_preserve_order([part for part in parts if part]))
    return text[:max_chars]


def _build_section_search_text_from_artifact(
    document: DocumentIR,
    entry: SectionIndexEntry,
    *,
    max_chars: int = 4000,
) -> str:
    parts = [
        document.file_name,
        " / ".join(entry.section_path),
        entry.title,
        entry.summary,
        " | ".join(entry.index_terms),
        entry.index_string,
    ]
    text = "\n".join(_dedupe_preserve_order([part for part in parts if part]))
    return text[:max_chars]


_HEADER_LIKE_TERMS = (
    "序号",
    "条目",
    "能力描述",
    "是否满足",
    "具体数值",
    "证明材料",
    "应答",
    "答案",
    "sheet",
)
_MATERIAL_LIKE_TERMS = ("证明材料", "证明文件", "附件", "照片", "图片", "截图")


def _is_header_like_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return False
    if normalized in _HEADER_LIKE_TERMS:
        return True
    return sum(term in normalized for term in _HEADER_LIKE_TERMS) >= 2


def _is_material_like_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return False
    return any(term in normalized for term in _MATERIAL_LIKE_TERMS)


def _header_like_penalty(record: BlockRecord) -> float:
    metadata = record.metadata or {}
    if metadata.get("is_header_row"):
        return -0.38
    row_header = str(metadata.get("row_header", "")).strip()
    if _is_header_like_text(row_header):
        return -0.18
    cells = metadata.get("cells")
    if isinstance(cells, dict):
        values = [str(value).strip() for value in cells.values() if str(value).strip()]
        header_like_count = sum(1 for value in values if _is_header_like_text(value))
        if values and header_like_count >= max(2, len(values) - 1):
            return -0.38
    return 0.0


def _domain_alignment_adjustment(query_text: str, record: BlockRecord) -> float:
    normalized_query = normalize_text(query_text)
    combined = normalize_text(f"{record.search_text} {record.text}")
    adjustment = 0.0
    if "地址" in query_text:
        if any(token in combined for token in ("康定路", "秦皇大道", "位于", "详细地址", "数据中心位置")):
            adjustment += 0.28
        elif any(token in combined for token in ("电话", "邮箱", "联系人", "值班室")):
            adjustment -= 0.36
        elif not any(token in combined for token in ("省", "市", "区", "路", "号", "位于")):
            adjustment -= 0.36
    if "精密空调" in query_text and not any(token in combined for token in ("精密空调", "无精密空调", "未配置精密空调")):
        adjustment -= 0.28
    if "柴油发电机" in query_text and any(token in query_text for token in ("10KV", "400V", "中压", "低压")):
        if "柴油发电机" not in combined or not any(token in combined for token in ("10kv", "400v", "中压", "低压")):
            adjustment -= 0.32
    if "空载" in query_text or "带载" in query_text:
        if not ("柴油发电机" in combined and any(token in combined for token in ("空载", "带载", "月", "季度", "测试", "记录"))):
            adjustment -= 0.28
    if "冷冻水" in query_text and "冷却水" in query_text:
        if not (any(token in combined for token in ("冷冻水", "冷却水")) and any(token in combined for token in ("环形", "双阀", "单阀", "支管", "冗余"))):
            adjustment -= 0.28
    if "可用性" in query_text or "不可用时间" in query_text:
        if not any(token in combined for token in ("可用性", "99.99", "分钟", "不可用")):
            adjustment -= 0.20
    if "扩容" in query_text and not any(token in combined for token in ("扩容", "周期")):
        adjustment -= 0.18
    if "运营商" in query_text and not any(token in combined for token in ("运营商", "骨干", "城域", "本地接入", "不涉及", "接入")):
        adjustment -= 0.30
    if "带宽" in query_text and "共享" in query_text and not any(token in combined for token in ("带宽", "共享", "不存在")):
        adjustment -= 0.30
    if "ddos" in normalized_query and not any(token in combined for token in ("ddos", "攻击", "清洗", "防护")):
        adjustment -= 0.20
    if "北向接口" in query_text:
        if any(token in combined for token in ("北向接口", "实时采集", "接入动环系统", "接入监控", "实时传输")):
            adjustment += 0.18
        elif not any(token in combined for token in ("北向接口", "实时采集", "接入动环系统", "接入监控", "实时传输", "动环")):
            adjustment -= 0.32
    if "端口" in query_text and not any(token in combined for token in ("端口", "80", "443", "8080", "备案", "封堵", "限制")):
        adjustment -= 0.32
    if "端口" in query_text and "限制" in query_text and "端口类型" in combined and not any(
        token in combined for token in ("备案", "封堵", "限制")
    ):
        adjustment -= 0.30
    if "网络监控" in query_text or any(token in query_text for token in ("流量监控", "丢包", "时延", "拨测")):
        if any(token in combined for token in ("流量", "丢包", "时延", "拨测", "监控", "跳数")):
            adjustment += 0.18
        if "端口类型" in combined and not any(token in combined for token in ("流量", "丢包", "时延", "拨测", "监控")):
            adjustment -= 0.34
    if "入楼管井" in query_text:
        if any(token in combined for token in ("双路由", "双v字", "两套", "骨干网", "省网", "上联")):
            adjustment += 0.16
        if any(token in combined for token in ("供水", "补水", "冷却", "制冷")):
            adjustment -= 0.36
    if "巡检" in query_text and "频率" in query_text:
        if any(token in combined for token in ("每日巡检", "巡检", "异常处理", "重保服务")):
            adjustment += 0.14
        if "变频器频率" in combined and "巡检" not in combined:
            adjustment -= 0.40
    if "油库" in query_text or "油站" in query_text:
        if any(token in combined for token in ("油库", "油罐", "供油协议", "油站")):
            adjustment += 0.14
        elif "供油" not in combined:
            adjustment -= 0.24
    if "10kv" in normalized_query and any(token in query_text for token in ("变电站", "市电", "载荷", "负载")):
        if not (any(token in combined for token in ("10kv", "市电")) and any(token in combined for token in ("两路", "双路", "2路"))):
            adjustment -= 0.16
    return adjustment


def _quality_adjustment(query_text: str, record: BlockRecord) -> float:
    adjustment = _header_like_penalty(record)
    if record.block_type == BlockType.SHEET:
        adjustment -= 0.18
    elif record.block_type == BlockType.HEADING:
        adjustment -= 0.08
    if _is_material_like_text(record.text) or _is_material_like_text(str(record.metadata.get("row_header", ""))):
        adjustment -= 0.12
    adjustment += _domain_alignment_adjustment(query_text, record)
    return adjustment


def _compose_score(
    query_text: str,
    record: BlockRecord,
    *,
    block_score: float,
    section_score: float,
    rerank_score: float = 0.0,
    use_rerank: bool = False,
) -> float:
    lexical_score = similarity(query_text, record.search_text)
    if use_rerank:
        score = block_score * 0.25 + section_score * 0.15 + lexical_score * 0.15 + rerank_score * 0.45
    else:
        score = block_score * 0.58 + section_score * 0.22 + lexical_score * 0.20
    score += _quality_adjustment(query_text, record)
    return max(0.0, score)


@dataclass
class VectorRetrievalIndex:
    section_store: SupportsVectorStore
    block_store: SupportsVectorStore
    embed_texts: Callable[[list[str]], list[list[float]]]
    rerank_documents: RerankDocuments | None = None
    sections: dict[str, SectionRecord] = field(default_factory=dict)
    blocks: dict[str, BlockRecord] = field(default_factory=dict)

    def index_document(self, document: DocumentIR) -> None:
        self._index_document_internal(document, section_artifact=None, persist_vectors=True)

    def index_document_with_section_artifact(
        self,
        document: DocumentIR,
        section_artifact: SectionIndexArtifact,
    ) -> None:
        self._index_document_internal(document, section_artifact=section_artifact, persist_vectors=True)

    def load_document_with_section_artifact(
        self,
        document: DocumentIR,
        section_artifact: SectionIndexArtifact,
    ) -> None:
        self._index_document_internal(document, section_artifact=section_artifact, persist_vectors=False)

    def _index_document_internal(
        self,
        document: DocumentIR,
        *,
        section_artifact: SectionIndexArtifact | None,
        persist_vectors: bool,
    ) -> None:
        block_records: list[BlockRecord] = []
        grouped_block_ids: dict[str, list[str]] = defaultdict(list)
        section_titles: dict[str, str] = {}
        section_paths: dict[str, list[str]] = {}

        for order_index, block in enumerate(document.blocks):
            section_id = block.section_id or _derive_section_id(document, block)
            block.section_id = section_id
            block_record = BlockRecord(
                block_id=block.block_id,
                document_id=document.document_id,
                file_name=document.file_name,
                section_id=section_id,
                section_path=list(block.section_path),
                block_type=block.block_type,
                text=block.text,
                location=block.location.model_copy(deep=True),
                metadata=dict(block.metadata),
                search_text=build_block_search_text(document, block),
                order_index=order_index,
            )
            block_records.append(block_record)
            self.blocks[block_record.block_id] = block_record
            grouped_block_ids[section_id].append(block_record.block_id)
            section_titles.setdefault(section_id, _derive_section_title(document, block))
            section_paths.setdefault(section_id, list(block.section_path))

        if not block_records:
            return

        if persist_vectors:
            block_embeddings = self.embed_texts([record.search_text for record in block_records])
            for record, embedding in zip(block_records, block_embeddings, strict=False):
                self.block_store.upsert(
                    record.block_id,
                    embedding,
                    metadata={
                        "document_id": record.document_id,
                        "section_id": record.section_id,
                        "file_name": record.file_name,
                        "sheet_name": record.location.sheet_name,
                    },
                )

        section_records = self._build_section_records(
            document=document,
            grouped_block_ids=grouped_block_ids,
            section_titles=section_titles,
            section_paths=section_paths,
            section_artifact=section_artifact,
        )
        for record in section_records:
            self.sections[record.section_id] = record

        if persist_vectors:
            section_embeddings = self.embed_texts([record.search_text for record in section_records])
            for record, embedding in zip(section_records, section_embeddings, strict=False):
                self.section_store.upsert(
                    record.section_id,
                    embedding,
                    metadata={
                        "document_id": record.document_id,
                        "file_name": record.file_name,
                        "title": record.title,
                    },
                )

    def _build_section_records(
        self,
        *,
        document: DocumentIR,
        grouped_block_ids: dict[str, list[str]],
        section_titles: dict[str, str],
        section_paths: dict[str, list[str]],
        section_artifact: SectionIndexArtifact | None,
    ) -> list[SectionRecord]:
        if section_artifact is None:
            metadata_by_section_id = self._infer_section_metadata_without_artifact(
                grouped_block_ids=grouped_block_ids,
                section_paths=section_paths,
            )
            section_records: list[SectionRecord] = []
            for section_id, block_ids in grouped_block_ids.items():
                metadata = metadata_by_section_id.get(section_id, {})
                record = SectionRecord(
                    section_id=section_id,
                    document_id=document.document_id,
                    file_name=document.file_name,
                    title=section_titles.get(section_id, document.file_name),
                    section_path=section_paths.get(section_id, []),
                    block_ids=block_ids,
                    search_text="",
                    metadata=metadata,
                )
                record.search_text = _build_section_search_text(
                    record,
                    [self.blocks[block_id] for block_id in block_ids],
                )
                section_records.append(record)
            return section_records

        entries_by_id = {entry.section_id: entry for entry in section_artifact.entries}
        descendants_by_id: dict[str, set[str]] = {
            section_id: set() for section_id in entries_by_id
        }
        for entry in sorted(section_artifact.entries, key=lambda item: item.level, reverse=True):
            descendants = descendants_by_id.setdefault(entry.section_id, set())
            descendants.add(entry.section_id)
            for child_id in entry.child_section_ids:
                descendants.update(descendants_by_id.setdefault(child_id, {child_id}))

        section_records: list[SectionRecord] = []
        for entry in section_artifact.entries:
            descendant_section_ids = sorted(descendants_by_id.get(entry.section_id, {entry.section_id}))
            descendant_block_ids: list[str] = []
            for descendant_section_id in descendant_section_ids:
                descendant_block_ids.extend(grouped_block_ids.get(descendant_section_id, []))
            descendant_block_ids = list(dict.fromkeys(descendant_block_ids))
            section_records.append(
                SectionRecord(
                    section_id=entry.section_id,
                    document_id=document.document_id,
                    file_name=document.file_name,
                    title=entry.title,
                    section_path=list(entry.section_path),
                    block_ids=descendant_block_ids,
                    search_text=_build_section_search_text_from_artifact(document, entry),
                    metadata={
                        "parent_section_id": entry.parent_section_id,
                        "level": entry.level,
                        "direct_block_ids": list(entry.direct_block_ids),
                        "child_section_ids": list(entry.child_section_ids),
                        "descendant_section_ids": descendant_section_ids,
                        "index_terms": list(entry.index_terms),
                        "summary": entry.summary,
                        "index_string": entry.index_string,
                    },
                )
            )
        return section_records

    def _infer_section_metadata_without_artifact(
        self,
        *,
        grouped_block_ids: dict[str, list[str]],
        section_paths: dict[str, list[str]],
    ) -> dict[str, dict]:
        path_to_section_id: dict[tuple[str, ...], str] = {
            tuple(path): section_id
            for section_id, path in section_paths.items()
        }
        parent_by_section_id: dict[str, str | None] = {}
        children_by_section_id: dict[str, list[str]] = {section_id: [] for section_id in grouped_block_ids}

        for section_id, path in section_paths.items():
            path_tuple = tuple(path)
            parent_section_id: str | None = None
            for depth in range(len(path_tuple) - 1, -1, -1):
                candidate = path_tuple[:depth]
                if not candidate:
                    continue
                candidate_section_id = path_to_section_id.get(candidate)
                if candidate_section_id and candidate_section_id != section_id:
                    parent_section_id = candidate_section_id
                    break
            parent_by_section_id[section_id] = parent_section_id
            if parent_section_id is not None:
                children_by_section_id.setdefault(parent_section_id, []).append(section_id)

        descendants_by_section_id: dict[str, set[str]] = {
            section_id: {section_id}
            for section_id in grouped_block_ids
        }
        ordered_ids = sorted(grouped_block_ids, key=lambda item: len(section_paths.get(item, [])), reverse=True)
        for section_id in ordered_ids:
            parent_section_id = parent_by_section_id.get(section_id)
            if parent_section_id is None:
                continue
            descendants_by_section_id.setdefault(parent_section_id, {parent_section_id}).update(
                descendants_by_section_id.get(section_id, {section_id})
            )

        metadata_by_section_id: dict[str, dict] = {}
        for section_id in grouped_block_ids:
            metadata_by_section_id[section_id] = {
                "parent_section_id": parent_by_section_id.get(section_id),
                "level": len(section_paths.get(section_id, [])),
                "child_section_ids": children_by_section_id.get(section_id, []),
                "descendant_section_ids": sorted(descendants_by_section_id.get(section_id, {section_id})),
            }
        return metadata_by_section_id

    def _retrieve_hierarchical_sections(
        self,
        query_embedding: list[float],
        *,
        top_section_k: int,
        beam_width: int,
        max_depth: int = 8,
    ) -> list[RetrievedSection]:
        root_hits = self.section_store.search(
            query_embedding,
            max(top_section_k, beam_width),
            filters={"parent_section_id": None},
        )
        if not root_hits:
            root_hits = self.section_store.search(query_embedding, max(top_section_k, beam_width))
        if not root_hits:
            return []

        beam: list[SectionSearchCandidate] = [
            SectionSearchCandidate(
                section_id=hit.item_id,
                score=hit.score,
                parent_section_id=None,
                depth=0,
            )
            for hit in root_hits
            if hit.item_id in self.sections
        ]
        beam.sort(key=lambda item: item.score, reverse=True)
        beam = beam[:beam_width]
        if not beam:
            return []

        terminal_candidates: dict[str, SectionSearchCandidate] = {
            item.section_id: item for item in beam
        }
        frontier = beam
        depth = 0

        while frontier and depth < max_depth:
            parent_scores = {item.section_id: item.score for item in frontier}
            parent_ids = set(parent_scores)
            child_hits = self.section_store.search(
                query_embedding,
                max(top_section_k * max(beam_width, 1), beam_width),
                filters={"parent_section_id": parent_ids},
            )
            if not child_hits:
                break

            child_candidates: list[SectionSearchCandidate] = []
            parents_with_children: set[str] = set()
            for hit in child_hits:
                record = self.sections.get(hit.item_id)
                if record is None:
                    continue
                parent_section_id = record.metadata.get("parent_section_id")
                if parent_section_id not in parent_scores:
                    continue
                parents_with_children.add(parent_section_id)
                parent_score = parent_scores[parent_section_id]
                path_score = parent_score * 0.35 + hit.score * 0.65
                child_candidates.append(
                    SectionSearchCandidate(
                        section_id=hit.item_id,
                        score=path_score,
                        parent_section_id=parent_section_id,
                        depth=depth + 1,
                    )
                )

            if not child_candidates:
                break

            for candidate in frontier:
                if candidate.section_id not in parents_with_children:
                    terminal_candidates[candidate.section_id] = candidate

            child_candidates.sort(key=lambda item: item.score, reverse=True)
            frontier = child_candidates[:beam_width]
            for candidate in frontier:
                terminal_candidates[candidate.section_id] = candidate
            depth += 1

        final_candidates = sorted(terminal_candidates.values(), key=lambda item: item.score, reverse=True)[:beam_width]
        return [
            RetrievedSection(record=self.sections[item.section_id], score=item.score)
            for item in final_candidates
            if item.section_id in self.sections
        ]

    def _apply_rerank(self, query_text: str, retrieved_blocks: list[RetrievedBlock]) -> list[RetrievedBlock]:
        if self.rerank_documents is None or len(retrieved_blocks) < 2:
            return retrieved_blocks
        try:
            ranked_items = self.rerank_documents(
                query_text,
                [item.record.search_text for item in retrieved_blocks],
            )
        except Exception:
            return retrieved_blocks

        valid_ranked_items: list[tuple[int, float]] = []
        seen_indexes: set[int] = set()
        for index, score in ranked_items:
            if index in seen_indexes or index < 0 or index >= len(retrieved_blocks):
                continue
            seen_indexes.add(index)
            valid_ranked_items.append((index, score))
        if not valid_ranked_items:
            return retrieved_blocks

        normalized_scores = _normalize_rerank_scores(valid_ranked_items)
        reranked_blocks: list[RetrievedBlock] = []
        for index, item in enumerate(retrieved_blocks):
            rerank_score = normalized_scores.get(index, 0.0)
            final_score = _compose_score(
                query_text,
                item.record,
                block_score=item.block_score,
                section_score=item.section_score,
                rerank_score=rerank_score,
                use_rerank=index in normalized_scores,
            )
            reranked_blocks.append(
                RetrievedBlock(
                    record=item.record,
                    score=final_score,
                    block_score=item.block_score,
                    section_score=item.section_score,
                    rerank_score=rerank_score,
                    matched_query=item.matched_query,
                    query_occurrences=item.query_occurrences,
                    is_neighbor_expanded=item.is_neighbor_expanded,
                    expansion_source_block_id=item.expansion_source_block_id,
                )
            )
        reranked_blocks.sort(key=lambda item: item.score, reverse=True)
        return reranked_blocks

    def rerank_merged_blocks(
        self,
        query_text: str,
        retrieved_blocks: list[RetrievedBlock],
        *,
        base_score_weight: float = 0.45,
        rerank_weight: float = 0.55,
    ) -> list[RetrievedBlock]:
        if self.rerank_documents is None or len(retrieved_blocks) < 2:
            return retrieved_blocks
        try:
            ranked_items = self.rerank_documents(
                query_text,
                [item.record.search_text for item in retrieved_blocks],
            )
        except Exception:
            return retrieved_blocks

        valid_ranked_items: list[tuple[int, float]] = []
        seen_indexes: set[int] = set()
        for index, score in ranked_items:
            if index in seen_indexes or index < 0 or index >= len(retrieved_blocks):
                continue
            seen_indexes.add(index)
            valid_ranked_items.append((index, score))
        if not valid_ranked_items:
            return retrieved_blocks

        normalized_scores = _normalize_rerank_scores(valid_ranked_items)
        reranked_blocks: list[RetrievedBlock] = []
        for index, item in enumerate(retrieved_blocks):
            rerank_score = normalized_scores.get(index, 0.0)
            final_score = item.score * base_score_weight + rerank_score * rerank_weight
            reranked_blocks.append(
                RetrievedBlock(
                    record=item.record,
                    score=final_score,
                    block_score=item.block_score,
                    section_score=item.section_score,
                    rerank_score=rerank_score,
                    matched_query=item.matched_query,
                    query_occurrences=item.query_occurrences,
                    is_neighbor_expanded=item.is_neighbor_expanded,
                    expansion_source_block_id=item.expansion_source_block_id,
                )
            )
        reranked_blocks.sort(key=lambda item: item.score, reverse=True)
        return reranked_blocks

    def expand_neighbors(
        self,
        retrieved_blocks: list[RetrievedBlock],
        *,
        window: int = 1,
        max_extra: int = 4,
    ) -> list[RetrievedBlock]:
        if window <= 0 or max_extra <= 0:
            return []
        expanded: list[RetrievedBlock] = []
        seen_block_ids = {item.record.block_id for item in retrieved_blocks}
        for seed in retrieved_blocks:
            if len(expanded) >= max_extra:
                break
            if seed.record.block_type in {BlockType.HEADING, BlockType.SHEET}:
                continue
            section = self.sections.get(seed.record.section_id)
            if section is None:
                continue
            try:
                origin_index = section.block_ids.index(seed.record.block_id)
            except ValueError:
                continue
            for distance in range(1, window + 1):
                for offset in (-distance, distance):
                    neighbor_index = origin_index + offset
                    if neighbor_index < 0 or neighbor_index >= len(section.block_ids):
                        continue
                    neighbor_block_id = section.block_ids[neighbor_index]
                    if neighbor_block_id in seen_block_ids:
                        continue
                    neighbor_record = self.blocks.get(neighbor_block_id)
                    if neighbor_record is None:
                        continue
                    if neighbor_record.block_type in {BlockType.HEADING, BlockType.SHEET}:
                        continue
                    seen_block_ids.add(neighbor_block_id)
                    expanded.append(
                        RetrievedBlock(
                            record=neighbor_record,
                            score=max(0.0, seed.score - 0.06 - 0.02 * (distance - 1)),
                            block_score=max(0.0, seed.block_score - 0.04 * distance),
                            section_score=seed.section_score,
                            rerank_score=seed.rerank_score,
                            matched_query=seed.matched_query,
                            query_occurrences=1,
                            is_neighbor_expanded=True,
                            expansion_source_block_id=seed.record.block_id,
                        )
                    )
                    if len(expanded) >= max_extra:
                        break
                if len(expanded) >= max_extra:
                    break
        return expanded

    def retrieve(
        self,
        query_text: str,
        *,
        top_section_k: int,
        top_block_k: int,
        section_beam_width: int = 3,
    ) -> list[RetrievedBlock]:
        if not query_text.strip() or not self.sections or not self.blocks:
            return []
        query_embedding = self.embed_texts([query_text])[0]
        retrieved_sections = self._retrieve_hierarchical_sections(
            query_embedding,
            top_section_k=top_section_k,
            beam_width=max(1, section_beam_width),
        )
        if not retrieved_sections:
            section_hits = self.section_store.search(query_embedding, top_section_k)
            retrieved_sections = [
                RetrievedSection(record=self.sections[hit.item_id], score=hit.score)
                for hit in section_hits
                if hit.item_id in self.sections
            ]
        section_scores: dict[str, float] = {}
        for item in retrieved_sections:
            candidate_section_ids = {item.record.section_id}
            descendant_section_ids = item.record.metadata.get("descendant_section_ids", [])
            if isinstance(descendant_section_ids, list):
                candidate_section_ids.update(
                    section_id
                    for section_id in descendant_section_ids
                    if isinstance(section_id, str) and section_id
                )
            for section_id in candidate_section_ids:
                section_scores[section_id] = max(item.score, section_scores.get(section_id, 0.0))
        block_filters = {"section_id": set(section_scores)} if section_scores else None
        raw_block_hits = self.block_store.search(
            query_embedding,
            max(top_block_k * 3, top_block_k),
            filters=block_filters,
        )
        retrieved_blocks: list[RetrievedBlock] = []
        for hit in raw_block_hits:
            record = self.blocks.get(hit.item_id)
            if record is None:
                continue
            section_score = section_scores.get(record.section_id, 0.0)
            final_score = _compose_score(
                query_text,
                record,
                block_score=hit.score,
                section_score=section_score,
            )
            retrieved_blocks.append(
                RetrievedBlock(
                    record=record,
                    score=final_score,
                    block_score=hit.score,
                    section_score=section_score,
                    rerank_score=0.0,
                    matched_query=query_text,
                )
            )
        retrieved_blocks.sort(key=lambda item: item.score, reverse=True)
        retrieved_blocks = self._apply_rerank(query_text, retrieved_blocks)
        return retrieved_blocks[:top_block_k]
