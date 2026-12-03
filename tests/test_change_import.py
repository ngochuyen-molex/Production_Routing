"""import-change: request form (two-row Before / After header) -> flat change template. No SAP, no Snowflake."""
import pytest
from openpyxl import Workbook, load_workbook

from routing.pipelines import change_import
from routing.model.requests import request_from_row
from test_routing_run import MAT


def write_form(path):
    book = Workbook()
    book.active.title = "Cover page"
    ws = book.create_sheet("20261126")
    ws.append(["", "", "Routing, Work Center, Packing update request"])
    labels = [None] * 30
    labels[2], labels[15] = "Before", "After"
    ws.append(labels)
    block = ["Resource\n(Line/ Machine)", "Tool\n(Mold/ Die)", "Capacity", "Unit", "ME (%)", "MU (%) ",
             "MM Ratio", "Tool Cavity", "Packing level", "Packing SPQ", "Length of Break", "Maintenance",
             "Print Queue"]
    ws.append(["No.", "Material", *block, *block, "Expected Completion Date", "Changed Reason"])
    side = lambda cap: ["MF15-17", "L505276A", cap, "Shot/H", 0.975, 0.85, 6, 8, "", "", "", "", ""]
    ws.append([1, MAT, *side(837), *side(720), "2026-11-27", "actual production"])
    book.save(path)


def test_import_form_writes_flat_template_that_run_change_reads(tmp_path):
    form = tmp_path / "form.xlsx"
    write_form(form)
    out = change_import.import_form(form, dept="MD")
    assert out.name == "form - change.xlsx"
    ws = load_workbook(out).active
    header = [c.value for c in ws[1]]
    assert header == change_import.TEMPLATE_COLUMNS
    assert not {"Packing level", "Expected Completion Date", "Changed Reason"} & set(header)
    row = dict(zip(header, [c.value for c in ws[2]]))
    assert (row["Material"], row["Resource"], row["Tool"], row["After Resource"]) == (MAT, "MF15-17", "L505276A", "MF15-17")
    assert (row["Before Capacity"], row["After Capacity"], row["Before Efficiency"], row["After Tool Cavity"]) == (837, 720, 0.975, 8)
    request = request_from_row(2, row)                   # what run-change reads
    assert request.params.before.capacity == 837 and request.params.after.capacity == 720


def test_form_sheet_needs_sheet_when_several_have_rows(tmp_path):
    form = tmp_path / "form.xlsx"
    write_form(form)
    book = load_workbook(form)
    copy = book.copy_worksheet(book["20261126"])
    copy.title = "20261201"
    book.save(form)
    with pytest.raises(ValueError, match="pass --sheet"):
        change_import.read_form(form)
    assert len(change_import.read_form(form, sheet="20261201")) == 1


def test_change_template_has_header_only(tmp_path):
    ws = load_workbook(change_import.write_template(tmp_path / "t.xlsx")).active
    assert [c.value for c in ws[1]] == change_import.TEMPLATE_COLUMNS and ws.max_row == 1
