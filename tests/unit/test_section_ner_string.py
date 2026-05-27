from __future__ import annotations

import json
import re

from docx import Document
from openpyxl import Workbook

from datacenter_rag.llm.providers import LLMResponse
from datacenter_rag.section_ner_string.builder import SectionNERStringPipeline
from datacenter_rag.section_ner_string.hierarchy import build_section_hierarchy


class _StubLLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, messages):
        prompt = messages[-1].content
        self.prompts.append(prompt)
        title_match = re.search(r'"section_title":\s*"([^"]+)"', prompt)
        title = title_match.group(1) if title_match is not None else "UNKNOWN"
        payload = {
            "summary": f"{title} 检索摘要",
            "index_terms": [title, "关键术语"],
            "index_string": f"{title} | 关键术语",
        }
        return LLMResponse(text=json.dumps(payload, ensure_ascii=False))


def test_build_section_hierarchy_keeps_nested_word_sections(tmp_path, container):
    source = Document()
    source.add_paragraph("一、总则")
    source.add_paragraph("总则内容")
    source.add_paragraph("1、供电系统")
    source.add_paragraph("双路供电，配置柴油发电机。")
    source.add_paragraph("2、空调系统")
    source.add_paragraph("机房采用空调下送风方式。")

    docx_path = tmp_path / "nested.docx"
    source.save(docx_path)

    document = container.parser_factory.parse(docx_path)
    hierarchy = build_section_hierarchy(document)

    nodes = {tuple(node.section_path): node for node in hierarchy.nodes_by_id.values()}
    assert tuple() in nodes
    assert ("一、总则",) in nodes
    assert ("一、总则", "1、供电系统") in nodes
    assert ("一、总则", "2、空调系统") in nodes
    assert nodes[("一、总则",)].child_section_ids


def test_section_ner_pipeline_builds_leaf_first_and_reuses_child_index_strings(tmp_path, container):
    source = Document()
    source.add_paragraph("一、总则")
    source.add_paragraph("总则内容")
    source.add_paragraph("1、供电系统")
    source.add_paragraph("双路供电，配置柴油发电机。")

    docx_path = tmp_path / "leaf_first.docx"
    source.save(docx_path)
    document = container.parser_factory.parse(docx_path)

    llm = _StubLLM()
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=llm,
        llm_model="stub-gpt",
        output_dir=tmp_path / "artifacts",
    )
    artifact = pipeline.build_document(document, force=True)

    assert artifact.entries
    assert len(llm.prompts) >= 2
    assert any("1、供电系统 | 关键术语" in prompt for prompt in llm.prompts[1:])
    parent_entry = next(entry for entry in artifact.entries if entry.title == "一、总则")
    child_entry = next(entry for entry in artifact.entries if entry.title == "1、供电系统")
    assert child_entry.index_string in parent_entry.index_string


def test_section_ner_pipeline_skips_parent_llm_when_only_children_supply_content(tmp_path, container):
    source = Document()
    source.add_paragraph("一、总则")
    source.add_paragraph("1、供电系统")
    source.add_paragraph("双路供电，配置柴油发电机。")

    docx_path = tmp_path / "child_only.docx"
    source.save(docx_path)
    document = container.parser_factory.parse(docx_path)

    llm = _StubLLM()
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=llm,
        llm_model="stub-gpt",
        output_dir=tmp_path / "artifacts",
    )
    artifact = pipeline.build_document(document, force=True)

    parent_entry = next(entry for entry in artifact.entries if entry.title == "一、总则")
    child_entry = next(entry for entry in artifact.entries if entry.title == "1、供电系统")
    assert child_entry.index_string in parent_entry.index_string
    assert parent_entry.index_string == child_entry.index_string
    assert len(llm.prompts) == 1


def test_section_ner_pipeline_builds_excel_sheet_and_category_sections(tmp_path, container):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "能力表"

    sheet.merge_cells("A1:D1")
    sheet["A1"] = "西咸数据中心维护能力知识库"
    sheet["A2"] = "序号"
    sheet["B2"] = "类别"
    sheet["C2"] = "能力描述"
    sheet["D2"] = "是否满足（具体数值）"
    sheet.merge_cells("A3:D3")
    sheet["A3"] = "一、供电环境"
    sheet["A4"] = "1"
    sheet["B4"] = "现场环境"
    sheet["C4"] = "是否具备双路供电"
    sheet["D4"] = "具备双路10kV市电"
    sheet["A5"] = "2"
    sheet["C5"] = "柴油发电机电压等级"
    sheet["D5"] = "10kV中压"

    xlsx_path = tmp_path / "sheet.xlsx"
    workbook.save(xlsx_path)
    document = container.parser_factory.parse(xlsx_path)

    llm = _StubLLM()
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=llm,
        llm_model="stub-gpt",
        output_dir=tmp_path / "artifacts",
    )
    artifact = pipeline.build_document(document, force=True)

    assert any(entry.title == "能力表" for entry in artifact.entries)
    assert any(entry.title == "一、供电环境" for entry in artifact.entries)


def test_parse_json_payload_handles_qwen_think_and_fenced_json(tmp_path, container):
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=_StubLLM(),
        llm_model="stub-gpt",
        output_dir=tmp_path / "artifacts",
    )
    response = LLMResponse(
        text=(
            "<think>先分析，再输出 JSON。</think>\n\n"
            "```json\n"
            '{"summary":"BGP协议配置说明","index_terms":["BGP"],"index_string":"BGP"}\n'
            "```"
        )
    )

    payload = pipeline._parse_json_payload(response)

    assert payload["summary"] == "BGP协议配置说明"
    assert payload["index_terms"] == ["BGP"]
    assert payload["index_string"] == "BGP"


def test_parse_json_payload_ignores_non_json_braces_in_think(tmp_path, container):
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=_StubLLM(),
        llm_model="stub-gpt",
        output_dir=tmp_path / "artifacts",
    )
    response = LLMResponse(
        text=(
            "<think>\n"
            "请按 schema 输出：{summary, index_terms, index_string}\n"
            "</think>\n"
            '{"summary":"消防系统说明","index_terms":["七氟丙烷"],"index_string":"七氟丙烷"}'
        )
    )

    payload = pipeline._parse_json_payload(response)

    assert payload["summary"] == "消防系统说明"
    assert payload["index_terms"] == ["七氟丙烷"]
    assert payload["index_string"] == "七氟丙烷"
