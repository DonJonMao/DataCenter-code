from __future__ import annotations

from hashlib import md5

from datacenter_rag.document_ir.models import BlockLocation, BlockType, DocumentBlock, DocumentIR, ParseTrace
from datacenter_rag.section_ner_string.models import SectionIndexArtifact, SectionIndexEntry


def build_section_index_document(
    source_document: DocumentIR,
    artifact: SectionIndexArtifact,
) -> DocumentIR:
    blocks_by_id = {block.block_id: block for block in source_document.blocks}
    blocks: list[DocumentBlock] = []
    for order_index, entry in enumerate(artifact.entries):
        source_locations = [
            blocks_by_id[block_id].location.model_dump(mode="json")
            for block_id in entry.direct_block_ids
            if block_id in blocks_by_id
        ]
        primary_location = (
            blocks_by_id[entry.direct_block_ids[0]].location.model_copy(deep=True)
            if entry.direct_block_ids and entry.direct_block_ids[0] in blocks_by_id
            else BlockLocation()
        )
        block_text = _render_section_block_text(entry)
        blocks.append(
            DocumentBlock(
                block_id=f"{source_document.document_id}-section-{order_index}",
                block_type=BlockType.PARAGRAPH,
                text=block_text,
                section_id=entry.section_id,
                section_path=list(entry.section_path),
                location=primary_location,
                metadata={
                    "source_document_id": source_document.document_id,
                    "source_file_name": source_document.file_name,
                    "source_path": source_document.source_path,
                    "source_section_id": entry.section_id,
                    "source_section_path": list(entry.section_path),
                    "source_direct_block_ids": list(entry.direct_block_ids),
                    "source_locations": source_locations,
                    "child_section_ids": list(entry.child_section_ids),
                    "parent_section_id": entry.parent_section_id,
                    "summary": entry.summary,
                    "index_terms": list(entry.index_terms),
                    "index_string": entry.index_string,
                    "is_leaf": entry.is_leaf,
                    "llm_model": artifact.llm_model,
                },
            )
        )

    document_id = md5(f"{source_document.document_id}:section-index".encode("utf-8")).hexdigest()[:16]
    return DocumentIR(
        document_id=document_id,
        file_name=f"{source_document.file_name}.section_index",
        doc_type="section_index",
        source_path=source_document.source_path,
        doc_date=source_document.doc_date,
        sheet_names=list(source_document.sheet_names),
        parent_context={
            "source_document_id": source_document.document_id,
            "source_file_name": source_document.file_name,
            "artifact_llm_model": artifact.llm_model,
        },
        child_document_ids=[source_document.document_id],
        markdown_snapshot="\n".join(block.text for block in blocks if block.text.strip()),
        blocks=blocks,
        parse_trace=ParseTrace(parser_name="section_ner_string"),
    )


def _render_section_block_text(entry: SectionIndexEntry) -> str:
    parts = [
        entry.title,
        " / ".join(entry.section_path),
        entry.summary,
        entry.index_string,
    ]
    return "\n".join(part for part in parts if part)
