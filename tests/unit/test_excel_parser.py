import base64

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage

from datacenter_rag.config import ParserSettings
from datacenter_rag.parsers.excel import ExcelParser
from datacenter_rag.retrieval.vector_retriever import build_block_search_text


_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9WnHCq4AAAAASUVORK5CYII="
)


def _write_tiny_png(path):
    path.write_bytes(_TINY_PNG)


def test_excel_parser_extracts_sheet_rows(container, sample_xlsx):
    document = container.parser_factory.parse(sample_xlsx)
    assert document.doc_type == "excel"
    assert "城东数据中心" in document.sheet_names
    assert any(block.location.sheet_name == "城东数据中心" for block in document.blocks)


def test_excel_parser_maps_real_wps_dispimg_rows_to_proof_refs(container, sample_xlsx):
    document = container.parser_factory.parse(sample_xlsx)

    category_heading = next(block for block in document.blocks if block.block_type.value == "heading" and block.text == "现场环境")
    row3_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "城东数据中心" and block.location.row_index == 3 and block.block_type.value == "table_row"
    )
    row4_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "城东数据中心" and block.location.row_index == 4 and block.block_type.value == "table_row"
    )

    assert category_heading.metadata["heading_source"] == "merged_category"
    assert category_heading.section_path == ["城东数据中心", "现场环境"]

    assert row3_block.section_path == ["城东数据中心", "现场环境"]
    assert row3_block.metadata["category"] == "现场环境"
    assert row3_block.metadata["proof_refs"]
    assert {proof_ref["anchor_cell"] for proof_ref in row3_block.metadata["proof_refs"]} == {"E3"}
    assert row3_block.metadata["proof_refs"][0]["source"] == "wps_dispimg"
    assert row3_block.metadata["proof_refs"][0]["path"].startswith("/xl/media/")
    assert "=DISPIMG" not in row3_block.text

    assert row4_block.section_path == ["城东数据中心", "现场环境"]
    assert row4_block.metadata["category_inherited"] is True
    assert {proof_ref["anchor_cell"] for proof_ref in row4_block.metadata["proof_refs"]} == {"E4"}


def test_excel_parser_keeps_multi_column_wps_images_even_without_headers(container, project_root):
    path = project_root / "知识数据" / "西咸" / "西咸数据中心1号楼维护能力知识库.xlsx"
    document = container.parser_factory.parse(path)

    row3_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "西咸数据中心1号楼" and block.location.row_index == 3 and block.block_type.value == "table_row"
    )
    row15_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "西咸数据中心1号楼" and block.location.row_index == 15 and block.block_type.value == "table_row"
    )

    assert row3_block.section_path == ["西咸数据中心1号楼", "动环-电气"]
    assert {proof_ref["anchor_cell"] for proof_ref in row3_block.metadata["proof_refs"]} == {"E3", "F3"}
    assert "=DISPIMG" not in row3_block.text

    assert row15_block.section_path == ["西咸数据中心1号楼", "动环-电气"]
    assert "G15" in {proof_ref["anchor_cell"] for proof_ref in row15_block.metadata["proof_refs"]}


def test_excel_parser_keeps_full_rows_and_header_context(tmp_path):
    image_path = tmp_path / "proof.png"
    _write_tiny_png(image_path)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "能力表"
    for column_index in range(1, 26):
        sheet.cell(row=1, column=column_index, value=f"表头{column_index}")
        sheet.cell(row=2, column=column_index, value=f"值{column_index}")
    for row_index in range(3, 306):
        sheet.cell(row=row_index, column=1, value=f"第{row_index}行")
    sheet.add_image(ExcelImage(str(image_path)), "B2")

    xlsx_path = tmp_path / "wide.xlsx"
    workbook.save(xlsx_path)

    parser = ExcelParser(ParserSettings())
    document = parser.parse(xlsx_path)

    sheet_block = next(block for block in document.blocks if block.block_type.value == "sheet" and block.text == "能力表")
    row2_block = next(block for block in document.blocks if block.location.sheet_name == "能力表" and block.location.row_index == 2)
    row305_block = next(
        block for block in document.blocks if block.location.sheet_name == "能力表" and block.location.row_index == 305
    )

    assert row2_block.section_id == sheet_block.section_id
    assert len(row2_block.metadata["cells"]) == 25
    assert row2_block.metadata["column_headers"]["A2"] == ["表头1"]
    assert row2_block.metadata["column_headers"]["Y2"] == ["表头25"]
    assert row2_block.metadata["header_rows"][0]["cells"]["A1"] == "表头1"
    assert row2_block.metadata["proof_refs"]
    assert row305_block.text == "A305=第305行"


def test_excel_parser_builds_sheet_sections_and_keeps_category_as_metadata(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "能力表"

    sheet.merge_cells("A1:E1")
    sheet["A1"] = "西咸数据中心维护能力知识库"

    sheet["A2"] = "序号"
    sheet["B2"] = "类别"
    sheet["C2"] = "能力描述"
    sheet["D2"] = "是否满足（具体数值）"
    sheet["E2"] = "证明材料"

    sheet.merge_cells("A3:E3")
    sheet["A3"] = "一、供电环境"

    sheet["A4"] = "1"
    sheet["B4"] = "现场环境"
    sheet["C4"] = "是否具备双路供电"
    sheet["D4"] = "具备双路10kV市电"

    sheet.merge_cells("B4:B7")

    sheet["A5"] = "2"
    sheet["C5"] = "两路进线是否来自不同变电站"
    sheet["D5"] = "是"

    sheet.merge_cells("A6:E6")
    sheet["A6"] = "（1）UPS系统"

    sheet["A7"] = "3"
    sheet["C7"] = "UPS配置方式"
    sheet["D7"] = "2N"

    xlsx_path = tmp_path / "sectioned.xlsx"
    workbook.save(xlsx_path)

    parser = ExcelParser(ParserSettings())
    document = parser.parse(xlsx_path)
    block_by_text = {block.text: block for block in document.blocks if block.text}

    sheet_block = next(block for block in document.blocks if block.block_type.value == "sheet" and block.text == "能力表")
    sheet_banner = block_by_text["西咸数据中心维护能力知识库"]
    top_heading = block_by_text["一、供电环境"]
    category_heading = block_by_text["现场环境"]
    nested_heading = block_by_text["（1）UPS系统"]
    row4_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "能力表" and block.location.row_index == 4 and block.block_type.value == "table_row"
    )
    row5_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "能力表" and block.location.row_index == 5 and block.block_type.value == "table_row"
    )
    row7_block = next(
        block
        for block in document.blocks
        if block.location.sheet_name == "能力表" and block.location.row_index == 7 and block.block_type.value == "table_row"
    )

    assert sheet_banner.block_type.value == "heading"
    assert sheet_banner.section_path == ["能力表"]
    assert sheet_banner.section_id == sheet_block.section_id
    assert sheet_banner.metadata["heading_source"] == "sheet_banner"

    assert top_heading.block_type.value == "heading"
    assert top_heading.section_path == ["能力表", "一、供电环境"]
    assert top_heading.metadata["heading_source"] == "cn_ordinal"

    assert category_heading.block_type.value == "heading"
    assert category_heading.section_path == ["能力表", "一、供电环境", "现场环境"]
    assert category_heading.metadata["heading_source"] == "merged_category"

    assert nested_heading.block_type.value == "heading"
    assert nested_heading.section_path == ["能力表", "一、供电环境", "现场环境", "（1）UPS系统"]
    assert nested_heading.metadata["heading_source"] == "paren_arabic_cn"

    assert row4_block.section_path == ["能力表", "一、供电环境", "现场环境"]
    assert row4_block.metadata["category"] == "现场环境"
    assert row4_block.metadata["sheet_banner"] == "西咸数据中心维护能力知识库"
    assert row4_block.metadata["column_headers"]["C4"] == ["能力描述"]

    assert row5_block.section_path == ["能力表", "一、供电环境", "现场环境"]
    assert row5_block.metadata["category"] == "现场环境"
    assert row5_block.metadata["category_inherited"] is True
    assert row5_block.metadata["column_headers"]["C5"] == ["能力描述"]

    assert row7_block.section_path == ["能力表", "一、供电环境", "现场环境", "（1）UPS系统"]
    assert row7_block.metadata["category"] == "现场环境"
    assert row7_block.metadata["category_inherited"] is True

    search_text = build_block_search_text(document, row5_block)
    assert "分类: 现场环境" in search_text
    assert "文档标题: 西咸数据中心维护能力知识库" in search_text
