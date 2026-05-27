import base64

from docx import Document

from datacenter_rag.config import ParserSettings
from datacenter_rag.parsers.docx import DocxParser


_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9WnHCq4AAAAASUVORK5CYII="
)


def _write_tiny_png(path):
    path.write_bytes(_TINY_PNG)


def test_docx_parser_extracts_blocks(container, sample_docx):
    document = container.parser_factory.parse(sample_docx)
    assert document.doc_type == "word"
    assert len(document.blocks) > 10
    assert any("机房基本情况说明" in block.text for block in document.blocks)
    assert any(block.block_type.value == "heading" for block in document.blocks)


def test_docx_parser_preserves_table_order_and_proof_refs(tmp_path):
    image_path = tmp_path / "proof.png"
    _write_tiny_png(image_path)

    source = Document()
    source.add_heading("供电章节", level=1)
    intro = source.add_paragraph("表格前说明")
    intro.add_run().add_picture(str(image_path))

    table = source.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "字段"
    table.rows[0].cells[1].text = "值"
    table.rows[1].cells[0].text = "市电"
    table.rows[1].cells[1].text = "两路"
    table.rows[1].cells[1].paragraphs[0].add_run().add_picture(str(image_path))

    source.add_heading("后续章节", level=1)
    source.add_paragraph("2026年4月1日")

    docx_path = tmp_path / "ordered.docx"
    source.save(docx_path)

    parser = DocxParser(ParserSettings())
    document = parser.parse(docx_path)

    block_texts = [block.text for block in document.blocks]
    intro_index = block_texts.index("表格前说明")
    table_header_index = block_texts.index("字段 | 值")
    table_data_index = block_texts.index("市电 | 两路")
    trailing_heading_index = block_texts.index("后续章节")

    assert intro_index < table_header_index < table_data_index < trailing_heading_index
    assert document.blocks[table_data_index].section_path == ["供电章节"]
    assert document.blocks[intro_index].section_id == document.blocks[table_data_index].section_id
    assert document.blocks[intro_index].metadata["proof_refs"]
    assert document.blocks[table_data_index].metadata["proof_refs"]
    assert document.doc_date == "2026年4月1日"


def test_docx_parser_detects_marker_headings_and_rejects_sentence_like_false_positive(tmp_path):
    source = Document()
    source.add_paragraph("一、机房环境情况说明")
    source.add_paragraph("1、温度与相对湿度")
    source.add_paragraph("（1）防火安全")
    source.add_paragraph("通信机房隔断、空调通风管道、窗帘、饰物均采用不燃或难燃材料。")
    source.add_paragraph("三、四层机房采用空调下送风方式")
    source.add_paragraph("2、洁净度")

    docx_path = tmp_path / "marker_heading.docx"
    source.save(docx_path)

    parser = DocxParser(ParserSettings())
    document = parser.parse(docx_path)
    block_by_text = {block.text: block for block in document.blocks}

    top_heading = block_by_text["一、机房环境情况说明"]
    second_heading = block_by_text["1、温度与相对湿度"]
    third_heading = block_by_text["（1）防火安全"]
    false_positive = block_by_text["三、四层机房采用空调下送风方式"]
    later_heading = block_by_text["2、洁净度"]

    assert top_heading.block_type.value == "heading"
    assert top_heading.metadata["heading_source"] == "cn_ordinal"
    assert top_heading.section_path == ["一、机房环境情况说明"]

    assert second_heading.block_type.value == "heading"
    assert second_heading.metadata["heading_source"] == "arabic_comma"
    assert second_heading.section_path == ["一、机房环境情况说明", "1、温度与相对湿度"]

    assert third_heading.block_type.value == "heading"
    assert third_heading.metadata["heading_source"] == "paren_arabic_cn"
    assert third_heading.section_path == ["一、机房环境情况说明", "1、温度与相对湿度", "（1）防火安全"]

    assert false_positive.block_type.value == "paragraph"
    assert false_positive.section_path == ["一、机房环境情况说明", "1、温度与相对湿度", "（1）防火安全"]

    assert later_heading.block_type.value == "heading"
    assert later_heading.section_path == ["一、机房环境情况说明", "2、洁净度"]


def test_docx_parser_builds_dynamic_levels_for_wrapped_and_bracketed_families(tmp_path):
    source = Document()
    source.add_paragraph("一、总则")
    source.add_paragraph("（一）基础条件")
    source.add_paragraph("[1] 机房结构")
    source.add_paragraph("1）围护要求")
    source.add_paragraph("2）门禁要求")
    source.add_paragraph("【二】配套条件")
    source.add_paragraph("[2] 空调系统")

    docx_path = tmp_path / "dynamic_marker_levels.docx"
    source.save(docx_path)

    parser = DocxParser(ParserSettings())
    document = parser.parse(docx_path)
    block_by_text = {block.text: block for block in document.blocks}

    top_heading = block_by_text["一、总则"]
    wrapped_cn_heading = block_by_text["（一）基础条件"]
    bracketed_arabic_heading = block_by_text["[1] 机房结构"]
    suffix_paren_heading = block_by_text["1）围护要求"]
    suffix_paren_sibling = block_by_text["2）门禁要求"]
    wrapped_cn_sibling = block_by_text["【二】配套条件"]
    bracketed_arabic_sibling = block_by_text["[2] 空调系统"]

    assert top_heading.block_type.value == "heading"
    assert top_heading.metadata["heading_source"] == "cn_ordinal"
    assert top_heading.section_path == ["一、总则"]

    assert wrapped_cn_heading.block_type.value == "heading"
    assert wrapped_cn_heading.metadata["heading_source"] == "wrapped_cn_ordinal"
    assert wrapped_cn_heading.section_path == ["一、总则", "（一）基础条件"]

    assert bracketed_arabic_heading.block_type.value == "heading"
    assert bracketed_arabic_heading.metadata["heading_source"] == "paren_arabic_cn"
    assert bracketed_arabic_heading.section_path == ["一、总则", "（一）基础条件", "[1] 机房结构"]

    assert suffix_paren_heading.block_type.value == "heading"
    assert suffix_paren_heading.metadata["heading_source"] == "arabic_paren_suffix"
    assert suffix_paren_heading.section_path == ["一、总则", "（一）基础条件", "[1] 机房结构", "1）围护要求"]

    assert suffix_paren_sibling.section_path == ["一、总则", "（一）基础条件", "[1] 机房结构", "2）门禁要求"]
    assert wrapped_cn_sibling.section_path == ["一、总则", "【二】配套条件"]
    assert bracketed_arabic_sibling.section_path == ["一、总则", "【二】配套条件", "[2] 空调系统"]
