from openpyxl import Workbook, load_workbook

from datacenter_rag.export_audit.exporter import Exporter
from datacenter_rag.filling_engine.models import FieldPatch, FillRun, PatchStatus


def test_exporter_writes_review_required_values_for_manual_check(tmp_path):
    template_path = tmp_path / "template.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet["C2"] = "问题"
    sheet["D2"] = None
    workbook.save(template_path)

    fill_run = FillRun(
        run_id="run-1",
        template_id="tpl-1",
        form_path=str(template_path),
        patches=[
            FieldPatch(
                field_id="Sheet1-D2",
                sheet_name="Sheet1",
                cell_coordinate="D2",
                status=PatchStatus.REVIEW_REQUIRED,
                value="满足要求",
                confidence=0.61,
                review_reason="需要人工确认。",
            )
        ],
        summary={"auto_filled": 0, "review_required": 1, "rejected": 0},
    )

    output_path = tmp_path / "output.xlsx"
    Exporter().apply_patches(template_path, fill_run, output_path)

    exported = load_workbook(output_path)
    cell = exported["Sheet1"]["D2"]
    assert cell.value == "满足要求"
    assert cell.comment is not None
    assert "待人工复核" in cell.comment.text
    assert exported["Sheet1"]["E1"].value == "答案"
    assert exported["Sheet1"]["F1"].value == "置信度"
    assert exported["Sheet1"]["G1"].value == "原文本"
    assert exported["Sheet1"]["H1"].value == "出处"


def test_exporter_writes_detail_columns_to_sheet_right_side_when_header_is_merged(tmp_path):
    template_path = tmp_path / "merged_template.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.merge_cells("A1:G2")
    sheet["A1"] = "云数据中心供应商机房信息调研表"
    sheet["A3"] = "类别"
    sheet["G3"] = "机房信息"
    sheet["G4"] = None
    workbook.save(template_path)

    fill_run = FillRun(
        run_id="run-2",
        template_id="tpl-2",
        form_path=str(template_path),
        patches=[
            FieldPatch(
                field_id="Sheet1-G4",
                sheet_name="Sheet1",
                cell_coordinate="G4",
                status=PatchStatus.REVIEW_REQUIRED,
                value="西咸4号楼",
                confidence=0.52,
                review_reason="需要人工确认。",
            )
        ],
        summary={"auto_filled": 0, "review_required": 1, "rejected": 0},
    )

    output_path = tmp_path / "merged_output.xlsx"
    Exporter().apply_patches(template_path, fill_run, output_path)

    exported = load_workbook(output_path)
    sheet = exported["Sheet1"]
    assert sheet["G4"].value == "西咸4号楼"
    assert sheet["H1"].value == "答案"
    assert sheet["I1"].value == "置信度"
    assert sheet["J1"].value == "原文本"
    assert sheet["K1"].value == "出处"
    assert sheet["H4"].value == "西咸4号楼"
