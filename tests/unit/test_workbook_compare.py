from openpyxl import Workbook

from datacenter_rag.evaluation.workbook_compare import compare_workbooks


def test_compare_workbooks_reads_values_from_same_template_cells(tmp_path):
    template_path = tmp_path / "template.xlsx"
    predicted_path = tmp_path / "predicted.xlsx"
    answer_path = tmp_path / "answer.xlsx"

    template = Workbook()
    template_sheet = template.active
    template_sheet.title = "Sheet1"
    template_sheet.append(["序号", "条目", "应答"])
    template_sheet.append([1, "机房是否有完善的动环监控系统？", None])
    template.save(template_path)

    predicted = Workbook()
    predicted_sheet = predicted.active
    predicted_sheet.title = "Sheet1"
    predicted_sheet.append(["序号", "条目", "应答"])
    predicted_sheet.append([1, "机房是否有完善的动环监控系统？", "有"])
    predicted.save(predicted_path)

    answer = Workbook()
    answer_sheet = answer.active
    answer_sheet.title = "Sheet1"
    answer_sheet.append(["序号", "条目", "应答"])
    answer_sheet.append([1, "机房是否有完善的动环监控系统？", "无"])
    answer.save(answer_path)

    report = compare_workbooks(template_path, predicted_path, answer_path)

    assert report.total_fields == 1
    assert report.exact_matches == 0
    assert report.mismatches == 1
    assert report.entries[0].cell_coordinate == "C2"
    assert report.entries[0].predicted_value == "有"
    assert report.entries[0].expected_value == "无"
