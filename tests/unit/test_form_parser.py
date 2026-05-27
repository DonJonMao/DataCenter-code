from openpyxl import Workbook

from datacenter_rag.form_understanding.parser import FormInspector


def test_form_inspector_detects_yingda_answer_column(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["序号", "类别", "条目", "应答"])
    sheet.append([1, "机房资质", "★ISO 27001 认证", None])
    sheet.append([2, None, "★等保等级认证证明（2级等保/3级等保/其它）", None])

    form_path = tmp_path / "form.xlsx"
    workbook.save(form_path)

    template = FormInspector().inspect(form_path)

    assert [field.cell_coordinate for field in template.fields] == ["D2", "D3"]
    assert template.fields[0].display_name == "机房资质 / ★ISO 27001 认证"
    assert template.fields[1].display_name == "★等保等级认证证明（2级等保/3级等保/其它）"


def test_form_inspector_prefers_actual_answer_column_over_instruction_and_example(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["云数据中心供应商机房信息调研表"])
    sheet.append([])
    sheet.append(["类别", "子类", "序号", "指标名称", "填写说明及标准", "机房信息（示例）", "机房信息"])
    sheet.append(["机房概况", "数据中心", 1, "机房名称", None, None, None])
    sheet.append([None, None, 2, "机房地址", None, None, None])
    sheet.append([None, None, 3, "机房选址是否存在洪水、滑坡等自然灾害风险", "是/否", "否", None])

    form_path = tmp_path / "form.xlsx"
    workbook.save(form_path)

    template = FormInspector().inspect(form_path)

    assert [field.cell_coordinate for field in template.fields] == ["G4", "G5", "G6"]
    assert template.fields[0].display_name == "机房概况 / 数据中心 / 机房名称"
    assert template.fields[1].display_name == "机房地址"
    assert template.fields[2].display_name == "机房选址是否存在洪水、滑坡等自然灾害风险"
    assert template.fields[2].row_context == ["3", "机房选址是否存在洪水、滑坡等自然灾害风险"]


def test_form_inspector_attaches_building_scope_hints_from_form_name(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["类别", "子类", "序号", "指标名称", "填写说明及标准", "机房信息（示例）", "机房信息"])
    sheet.append(["机房概况", "数据中心", 1, "机房名称", None, None, None])

    form_path = tmp_path / "西咸4号楼.xlsx"
    workbook.save(form_path)

    template = FormInspector().inspect(form_path)

    assert template.fields[0].metadata["query_scope_hints"] == ["西咸4号楼", "西咸 4号楼", "4号楼", "4#"]
