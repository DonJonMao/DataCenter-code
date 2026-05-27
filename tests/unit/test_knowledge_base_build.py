from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from openpyxl import Workbook

from datacenter_rag.knowledge_base_build.builder import KnowledgeBaseBuildPipeline
from datacenter_rag.knowledge_base_build.scope import resolve_knowledge_buckets
from datacenter_rag.llm.providers import LLMResponse
from datacenter_rag.retrieval.vector_retriever import VectorRetrievalIndex
from datacenter_rag.retrieval.vector_store import SQLiteVectorStore
from datacenter_rag.section_ner_string.hierarchy import build_section_hierarchy
from datacenter_rag.section_ner_string.models import SectionIndexArtifact, SectionIndexEntry


class _StubLLM:
    def generate(self, messages):
        prompt = messages[-1].content
        title = "UNKNOWN"
        marker = '"section_title": "'
        if marker in prompt:
            title = prompt.split(marker, 1)[1].split('"', 1)[0]
        payload = {
            "summary": f"{title} 摘要",
            "index_terms": [title, "关键术语"],
            "index_string": f"{title} | 关键术语",
        }
        return LLMResponse(text=json.dumps(payload, ensure_ascii=False))


def _stub_embed_texts(texts: list[str]) -> list[list[float]]:
    vocab = ["双路供电", "市电", "供电系统", "关键术语", "维护能力", "数据中心"]
    return [
        [1.0 if token in text else 0.0 for token in vocab]
        for text in texts
    ]


def test_sqlite_vector_store_persists_embeddings(tmp_path):
    db_path = tmp_path / "vectors.sqlite3"
    store = SQLiteVectorStore(db_path, collection_name="test")
    store.upsert("a", [1.0, 0.0], metadata={"group": "x"})
    store.upsert("b", [0.0, 1.0], metadata={"group": "y"})

    reopened = SQLiteVectorStore(db_path, collection_name="test")
    hits = reopened.search([1.0, 0.0], top_k=2)

    assert [item.item_id for item in hits] == ["a", "b"]
    filtered_hits = reopened.search([1.0, 0.0], top_k=2, filters={"group": "x"})
    assert [item.item_id for item in filtered_hits] == ["a"]


def test_vector_index_hierarchical_section_beam_keeps_top3_paths(tmp_path, container):
    document = Document()
    document.add_heading("总览", level=1)
    document.add_paragraph("这是总览。")
    document.add_heading("供电系统", level=1)
    document.add_heading("电气接入", level=2)
    document.add_paragraph("是否具备双路供电，进线电压等级；是，10kV。")
    document.add_heading("发电保障", level=2)
    document.add_paragraph("设置柴发备用电源。")
    path = tmp_path / "hierarchical.docx"
    document.save(path)

    parsed = container.parser_factory.parse(path)
    hierarchy = build_section_hierarchy(parsed)
    artifact = SectionIndexArtifact(
        document_id=parsed.document_id,
        file_name=parsed.file_name,
        doc_type=parsed.doc_type,
        source_path=parsed.source_path,
        llm_model="stub",
        entries=[
            SectionIndexEntry(
                section_id=node.section_id,
                title=node.title,
                section_path=node.section_path,
                level=node.level,
                parent_section_id=node.parent_section_id,
                child_section_ids=list(node.child_section_ids),
                source_kind=node.source_kind,
                is_leaf=not node.child_section_ids,
                direct_block_ids=[block.block_id for block in node.direct_blocks],
                direct_block_count=len(node.direct_blocks),
                summary="",
                index_terms=node.section_path[-1:] or [node.title],
                index_string=" | ".join(node.section_path) or node.title,
            )
            for node in sorted(hierarchy.nodes_by_id.values(), key=lambda item: (item.level, item.order_index))
        ],
    )

    def _stub_embed_texts(texts: list[str]) -> list[list[float]]:
        vocab = ["总览", "供电系统", "电气接入", "双路供电", "10kV", "柴发"]
        return [[1.0 if token in text else 0.0 for token in vocab] for text in texts]

    vector_index = VectorRetrievalIndex(
        section_store=SQLiteVectorStore(tmp_path / "vectors.sqlite3", collection_name="sections"),
        block_store=SQLiteVectorStore(tmp_path / "vectors.sqlite3", collection_name="blocks"),
        embed_texts=_stub_embed_texts,
    )
    vector_index.index_document_with_section_artifact(parsed, artifact)

    hits = vector_index.retrieve(
        "是否具备双路供电，进线电压等级",
        top_section_k=4,
        top_block_k=3,
        section_beam_width=3,
    )

    assert hits
    assert "双路供电" in hits[0].record.text


def test_resolve_knowledge_buckets_expands_site_shared_and_global_docs(tmp_path):
    knowledge_root = tmp_path / "知识数据"
    knowledge_root.mkdir()
    global_doc = knowledge_root / "陕西移动IDC对外服务知识库.xlsx"
    global_doc.write_text("placeholder", encoding="utf-8")
    xixian_dir = knowledge_root / "西咸"
    xixian_dir.mkdir()
    shared_word = xixian_dir / "中国移动（陕西西咸）数据中心机房情况说明介绍.docx"
    shared_word.write_text("placeholder", encoding="utf-8")
    building_1 = xixian_dir / "西咸数据中心1号楼维护能力知识库.xlsx"
    building_1.write_text("placeholder", encoding="utf-8")
    building_2 = xixian_dir / "西咸数据中心2号楼维护能力知识库.xlsx"
    building_2.write_text("placeholder", encoding="utf-8")

    buckets = resolve_knowledge_buckets(
        [global_doc, shared_word, building_1, building_2],
        knowledge_root=knowledge_root,
    )

    assert [bucket.knowledge_base_name for bucket in buckets] == ["西咸-1号楼", "西咸-2号楼"]
    for bucket in buckets:
        assert str(global_doc.resolve()) in bucket.global_paths
        assert str(shared_word.resolve()) in bucket.shared_paths
        assert len(bucket.source_paths) == 1


def test_vector_retrieval_uses_parent_section_artifact_to_reach_child_blocks(tmp_path, container):
    source = Document()
    source.add_paragraph("一、总则")
    source.add_paragraph("1、供电系统")
    source.add_paragraph("本机房具备双路供电。")
    docx_path = tmp_path / "parent_child.docx"
    source.save(docx_path)

    document = container.parser_factory.parse(docx_path)
    hierarchy = build_section_hierarchy(document)
    nodes_by_path = {tuple(node.section_path): node for node in hierarchy.nodes_by_id.values()}
    parent_node = nodes_by_path[("一、总则",)]
    child_node = nodes_by_path[("一、总则", "1、供电系统")]

    artifact = SectionIndexArtifact(
        document_id=document.document_id,
        file_name=document.file_name,
        doc_type=document.doc_type,
        source_path=document.source_path,
        llm_model="stub-gpt",
        entries=[
            SectionIndexEntry(
                section_id=parent_node.section_id,
                title=parent_node.title,
                section_path=parent_node.section_path,
                level=parent_node.level,
                parent_section_id=parent_node.parent_section_id,
                child_section_ids=parent_node.child_section_ids,
                source_kind=parent_node.source_kind,
                is_leaf=False,
                direct_block_ids=[],
                direct_block_count=0,
                summary="供电总述",
                index_terms=["双路供电"],
                index_string="双路供电",
            ),
            SectionIndexEntry(
                section_id=child_node.section_id,
                title=child_node.title,
                section_path=child_node.section_path,
                level=child_node.level,
                parent_section_id=child_node.parent_section_id,
                child_section_ids=[],
                source_kind=child_node.source_kind,
                is_leaf=True,
                direct_block_ids=[block.block_id for block in child_node.direct_blocks],
                direct_block_count=len(child_node.direct_blocks),
                summary="供电系统摘要",
                index_terms=["供电系统"],
                index_string="供电系统",
            ),
        ],
    )

    vector_index = VectorRetrievalIndex(
        section_store=SQLiteVectorStore(tmp_path / "vectors.sqlite3", collection_name="sections"),
        block_store=SQLiteVectorStore(tmp_path / "vectors.sqlite3", collection_name="blocks"),
        embed_texts=_stub_embed_texts,
    )
    vector_index.index_document_with_section_artifact(document, artifact)

    hits = vector_index.retrieve("双路供电", top_section_k=1, top_block_k=2)

    assert hits
    assert any("双路供电" in hit.record.text for hit in hits)


def test_knowledge_base_build_pipeline_creates_scoped_vector_manifests(tmp_path, container):
    knowledge_root = tmp_path / "知识数据"
    knowledge_root.mkdir()

    global_book = Workbook()
    global_sheet = global_book.active
    global_sheet.title = "全局"
    global_sheet["A1"] = "全局能力"
    global_sheet["A2"] = "能力描述"
    global_sheet["B2"] = "是否满足（具体数值）"
    global_sheet["A3"] = "维护能力"
    global_sheet["B3"] = "满足"
    global_path = knowledge_root / "陕西移动IDC对外服务知识库.xlsx"
    global_book.save(global_path)

    xixian_dir = knowledge_root / "西咸"
    xixian_dir.mkdir()
    shared_doc = Document()
    shared_doc.add_paragraph("一、机房介绍")
    shared_doc.add_paragraph("西咸数据中心具备双路供电。")
    shared_doc_path = xixian_dir / "中国移动（陕西西咸）数据中心机房情况说明介绍.docx"
    shared_doc.save(shared_doc_path)

    for building in (1, 2):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "能力表"
        sheet["A1"] = f"西咸数据中心{building}号楼维护能力知识库"
        sheet["A2"] = "能力描述"
        sheet["B2"] = "是否满足（具体数值）"
        sheet["A3"] = "是否具备双路供电"
        sheet["B3"] = f"{building}号楼具备双路供电"
        workbook.save(xixian_dir / f"西咸数据中心{building}号楼维护能力知识库.xlsx")
    (xixian_dir / "西咸数据中心3号楼维护能力知识库.xlsx").write_text("broken workbook", encoding="utf-8")

    pipeline = KnowledgeBaseBuildPipeline(
        parser_factory=container.parser_factory,
        llm_client=_StubLLM(),
        llm_model="stub-gpt",
        embed_texts=_stub_embed_texts,
        knowledge_root=knowledge_root,
        output_dir=tmp_path / "artifacts",
    )
    summary = pipeline.build_paths([knowledge_root], force=True)

    assert summary.knowledge_base_count == 2
    kb_names = {item.knowledge_base_name for item in summary.knowledge_bases}
    assert kb_names == {"西咸-1号楼", "西咸-2号楼"}
    assert any("3号楼" in item.get("knowledge_base_name", "") or "3号楼" in item.get("file_name", "") for item in summary.errors)
    for knowledge_base in summary.knowledge_bases:
        assert Path(knowledge_base.vector_db_path).exists()
        roles = {item.role for item in knowledge_base.documents}
        assert "global_shared" in roles
        assert "site_shared" in roles
        assert "scoped" in roles
        for mapping in knowledge_base.documents:
            assert Path(mapping.original_document_ir_path).exists()
            assert Path(mapping.section_artifact_path).exists()
            assert Path(mapping.section_index_document_ir_path).exists()
