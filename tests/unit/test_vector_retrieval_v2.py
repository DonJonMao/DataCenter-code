from docx import Document
from openpyxl import Workbook

from datacenter_rag.bootstrap import build_runtime_knowledge_base


def test_runtime_kb_builds_section_bound_two_stage_vector_retrieval(tmp_path, container):
    source = Document()
    source.add_heading("供电情况说明", level=1)
    source.add_paragraph("本机房有2路10kV市电引入，配置2台柴油发电机。")
    source.add_heading("机房环境情况说明", level=1)
    source.add_paragraph("通信机房隔断、空调通风管道、窗帘、饰物均采用不燃或难燃材料。")
    source.add_paragraph("机房采用空调下送风方式。")

    docx_path = tmp_path / "vector_v2.docx"
    source.save(docx_path)

    runtime_kb = build_runtime_knowledge_base(container, [docx_path])
    hits = runtime_kb.retrieve_blocks(
        "通信机房隔断 空调通风管道 窗帘 饰物 是否由防火材料构成",
        container.settings.retrieval,
    )

    assert hits
    assert runtime_kb.vector_index is not None
    top_hit = hits[0]
    assert top_hit.record.section_id
    assert top_hit.section_score > 0
    assert top_hit.record.section_path == ["机房环境情况说明"]
    assert "不燃或难燃材料" in top_hit.record.text
    assert any(section.title == "机房环境情况说明" for section in runtime_kb.vector_index.sections.values())


def test_runtime_kb_applies_reranker_to_block_candidates(tmp_path, container):
    source = Document()
    source.add_heading("机房环境情况说明", level=1)
    source.add_paragraph("机房采用空调下送风方式。")
    source.add_paragraph("通信机房隔断、空调通风管道、窗帘、饰物均采用不燃或难燃材料。")

    docx_path = tmp_path / "vector_v2_rerank.docx"
    source.save(docx_path)

    runtime_kb = build_runtime_knowledge_base(container, [docx_path])
    assert runtime_kb.vector_index is not None

    def fake_rerank(_query: str, documents: list[str]) -> list[tuple[int, float]]:
        ranked: list[tuple[int, float]] = []
        for index, document in enumerate(documents):
            score = 10.0 if "不燃或难燃材料" in document else 0.1
            ranked.append((index, score))
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked

    runtime_kb.vector_index.rerank_documents = fake_rerank
    hits = runtime_kb.retrieve_blocks("空调下送风方式", container.settings.retrieval)

    assert hits
    assert "不燃或难燃材料" in hits[0].record.text
    assert hits[0].rerank_score > 0.99


def test_runtime_kb_penalizes_header_like_rows_for_operator_query(tmp_path, container):
    knowledge_path = tmp_path / "operators.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "知识库"
    sheet.append(["序号", "能力描述", "是否满足（具体数值）", "证明材料"])
    sheet.append([1, "是否具备3大运营商本地接入（注明对接运营商骨干节点/城域节点）", "不涉及", "-"])
    workbook.save(knowledge_path)

    runtime_kb = build_runtime_knowledge_base(container, [knowledge_path])
    hits = runtime_kb.retrieve_blocks(
        "是否具备3大运营商本地接入（注明对接运营商骨干节点/城域节点）",
        container.settings.retrieval,
    )

    assert hits
    assert hits[0].record.metadata.get("is_header_row") is not True
    assert "不涉及" in hits[0].record.text


def test_runtime_kb_multi_query_retrieval_merges_hits_and_tracks_query_occurrences(tmp_path, container):
    source = Document()
    source.add_heading("机房环境情况说明", level=1)
    source.add_paragraph("通信机房隔断、空调通风管道、窗帘、饰物均采用不燃或难燃材料，机房采用空调下送风方式。")

    docx_path = tmp_path / "vector_v2_multi_query.docx"
    source.save(docx_path)

    runtime_kb = build_runtime_knowledge_base(container, [docx_path])
    retrieval_settings = container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 3, "top_k": 3})
    hits = runtime_kb.retrieve_blocks_multi(
        ["空调下送风方式", "不燃或难燃材料"],
        retrieval_settings,
        per_query_block_k=2,
        neighbor_window=0,
    )

    assert hits
    assert hits[0].query_occurrences >= 2
    assert hits[0].matched_query in {"空调下送风方式", "不燃或难燃材料"}


def test_runtime_kb_multi_query_retrieval_expands_neighbors_and_exports_diagnostics(tmp_path, container):
    source = Document()
    source.add_heading("网络能力说明", level=1)
    source.add_paragraph("带宽扩容机制说明。")
    source.add_paragraph("根据客户需求进行带宽能力的提供。")

    docx_path = tmp_path / "vector_v2_neighbor_expand.docx"
    source.save(docx_path)

    runtime_kb = build_runtime_knowledge_base(container, [docx_path])
    retrieval_settings = container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 4, "top_k": 4})
    hits = runtime_kb.retrieve_blocks_multi(
        ["带宽扩容机制"],
        retrieval_settings,
        per_query_block_k=1,
        neighbor_window=1,
        neighbor_limit=2,
    )

    assert hits
    expanded_hit = next(hit for hit in hits if hit.is_neighbor_expanded)
    evidence = runtime_kb.build_block_evidence(expanded_hit)

    assert expanded_hit.expansion_source_block_id is not None
    assert evidence["metadata"]["matched_query"] == "带宽扩容机制"
    assert evidence["metadata"]["is_neighbor_expanded"] is True


def test_runtime_kb_multi_query_retrieval_applies_final_rerank_with_original_question(tmp_path, container):
    source = Document()
    source.add_heading("空调系统说明", level=1)
    source.add_paragraph("空调系统具备高温告警能力。")
    source.add_paragraph("末端空调启用送/回风高温保护停机机制。")

    docx_path = tmp_path / "vector_v2_final_rerank.docx"
    source.save(docx_path)

    runtime_kb = build_runtime_knowledge_base(container, [docx_path])
    assert runtime_kb.vector_index is not None

    def fake_rerank(query: str, documents: list[str]) -> list[tuple[int, float]]:
        ranked: list[tuple[int, float]] = []
        for index, document in enumerate(documents):
            score = 10.0 if "送/回风高温保护停机机制" in document and "末端空调" in query else 0.1
            ranked.append((index, score))
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked

    runtime_kb.vector_index.rerank_documents = fake_rerank
    retrieval_settings = container.settings.retrieval.model_copy(
        update={"section_top_k": 3, "block_top_k": 4, "top_k": 4, "final_rerank_top_k": 3}
    )
    hits = runtime_kb.retrieve_blocks_multi(
        ["空调 高温保护", "高温停机 机制", "送风 回风 高温保护"],
        retrieval_settings,
        per_query_block_k=3,
        neighbor_window=0,
        final_rerank_query="末端空调是否启用送/回风高温保护停机机制",
        final_top_k=3,
    )

    assert hits
    assert len(hits) <= 3
    assert "送/回风高温保护停机机制" in hits[0].record.text
    assert hits[0].rerank_score > 0.99
