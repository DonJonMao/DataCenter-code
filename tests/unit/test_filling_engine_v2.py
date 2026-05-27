from docx import Document
from openpyxl import Workbook

from datacenter_rag.bootstrap import build_runtime_knowledge_base
from datacenter_rag.filling_engine.engine import FillingEngine
from datacenter_rag.filling_engine.mas_answer import MASAnswerDecision
from datacenter_rag.filling_engine.models import PatchStatus
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.form_understanding.parser import FormInspector


class _StubMASBuilder:
    def __init__(self, decision: MASAnswerDecision) -> None:
        self.decision = decision

    def build(self, field, block_hits, *, heuristic_candidate=None):
        return self.decision


def test_fill_template_v2_keeps_partial_mas_answer_as_review_candidate(tmp_path, container):
    knowledge = Document()
    knowledge.add_heading("网络能力说明", level=1)
    knowledge.add_paragraph("根据客户需求进行带宽能力的提供。")
    knowledge_path = tmp_path / "network.docx"
    knowledge.save(knowledge_path)

    form_path = tmp_path / "form.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["序号", "问题", "答案"])
    sheet.append([1, "IDC 网络出口带宽可以持续、快速的扩容，提供正常扩容周期", None])
    workbook.save(form_path)

    runtime_kb = build_runtime_knowledge_base(container, [knowledge_path])
    template = FormInspector().inspect(form_path)

    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    hits = runtime_kb.retrieve_blocks(
        "带宽 扩容",
        container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 3, "top_k": 3}),
    )
    engine.mas_answer_builder = _StubMASBuilder(
        MASAnswerDecision(
            answer="根据客户需求进行带宽能力的提供",
            confidence=0.62,
            abstain=False,
            answer_status="partial",
            used_hits=hits[:1],
            review_reason="扩容周期仍需人工确认。",
        )
    )
    engine._retrieve_blocks_v2 = lambda field: hits  # type: ignore[method-assign]

    fill_run = engine.fill_template_v2(template)

    patch = fill_run.patches[0]
    assert patch.status == PatchStatus.REVIEW_REQUIRED
    assert patch.value == "根据客户需求进行带宽能力的提供"
    assert patch.review_reason == "扩容周期仍需人工确认。"


def test_answer_needs_refinement_marks_overexpanded_structured_value_for_review(container):
    runtime_kb = container.seed_knowledge_base.clone()
    engine = FillingEngine(runtime_kb, container.validator, container.settings)

    assert (
        engine._answer_needs_refinement(
            "单机柜设计功率",
            "101（7KW）、201、202、203、204、301、302、304（5KW）、401（4KW）、402、403、404（12KW）",
        )
        is True
    )
    assert engine._answer_needs_refinement("机柜尺寸（U位）", "42U") is False


def test_runtime_kb_builds_expanded_section_context_for_mas(tmp_path, container):
    knowledge = Document()
    knowledge.add_heading("一、机房基本情况说明", level=1)
    knowledge.add_paragraph("中国移动（陕西西咸）数据中心位于陕西省咸阳市。")
    knowledge.add_paragraph("4#楼建筑面积20488.86m2（冷站142.97m2）。")
    knowledge_path = tmp_path / "knowledge.docx"
    knowledge.save(knowledge_path)

    runtime_kb = build_runtime_knowledge_base(container, [knowledge_path])
    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    field = FormField(
        field_id="field-1",
        sheet_name="Sheet1",
        cell_coordinate="G24",
        display_name="机房面积",
        row_index=24,
        row_context=["21", "机房面积"],
    )
    hits = runtime_kb.retrieve_blocks(
        "机房面积",
        container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 3, "top_k": 3}),
    )

    context_hits = runtime_kb.build_section_context_hits(hits, top_section_k=3)

    assert context_hits
    assert "一、机房基本情况说明" in context_hits[0].record.text
    assert "4#楼建筑面积20488.86m2" in context_hits[0].record.text


def test_fill_template_v2_forces_review_value_from_expanded_section_context(tmp_path, container):
    knowledge = Document()
    knowledge.add_heading("西咸数据中心4号楼", level=1)
    knowledge.add_heading("现场环境", level=2)
    knowledge.add_paragraph("数据中心位置，名称，机房名称。")
    knowledge.add_paragraph("陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心1666号4号楼。")
    knowledge_path = tmp_path / "knowledge.docx"
    knowledge.save(knowledge_path)

    form_path = tmp_path / "西咸4号楼.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["序号", "问题", "答案"])
    sheet.append([1, "机房地址", None])
    sheet.append([2, "机房名称", None])
    workbook.save(form_path)

    runtime_kb = build_runtime_knowledge_base(container, [knowledge_path])
    template = FormInspector().inspect(form_path)
    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    hits = runtime_kb.retrieve_blocks(
        "西咸4号楼 机房地址",
        container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 3, "top_k": 3}),
    )
    engine.mas_answer_builder = _StubMASBuilder(
        MASAnswerDecision(
            answer=None,
            confidence=0.41,
            abstain=True,
            answer_status="none",
            used_hits=[],
            review_reason="Force review fallback test.",
        )
    )
    engine._retrieve_blocks_v2 = lambda field: hits  # type: ignore[method-assign]

    fill_run = engine.fill_template_v2(template)

    address_patch = fill_run.patches[0]
    assert address_patch.status == PatchStatus.REVIEW_REQUIRED
    assert address_patch.value == "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心1666号4号楼"

    name_patch = fill_run.patches[1]
    assert name_patch.status == PatchStatus.REVIEW_REQUIRED
    assert name_patch.value == "西咸数据中心4号楼"


def test_fill_template_v2_never_leaves_review_value_empty_when_hits_exist(tmp_path, container):
    knowledge = Document()
    knowledge.add_heading("现场说明", level=1)
    knowledge.add_paragraph("这里只给出模糊现场描述。")
    knowledge_path = tmp_path / "knowledge.docx"
    knowledge.save(knowledge_path)

    form_path = tmp_path / "form.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["序号", "问题", "答案"])
    sheet.append([1, "是否满足特殊未知要求", None])
    workbook.save(form_path)

    runtime_kb = build_runtime_knowledge_base(container, [knowledge_path])
    template = FormInspector().inspect(form_path)
    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    hits = runtime_kb.retrieve_blocks(
        "特殊 未知 要求",
        container.settings.retrieval.model_copy(update={"section_top_k": 3, "block_top_k": 3, "top_k": 3}),
    )
    engine.mas_answer_builder = _StubMASBuilder(
        MASAnswerDecision(
            answer=None,
            confidence=0.11,
            abstain=True,
            answer_status="none",
            used_hits=[],
            review_reason="No usable answer.",
        )
    )
    engine._retrieve_blocks_v2 = lambda field: hits  # type: ignore[method-assign]

    fill_run = engine.fill_template_v2(template)

    patch = fill_run.patches[0]
    assert patch.status == PatchStatus.REVIEW_REQUIRED
    assert patch.value is not None
    assert patch.value.strip()
