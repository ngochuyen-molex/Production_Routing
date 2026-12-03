"""Preprocess change requests: the request form -> a flat change template that run-change can read.

    routing import-change FORM [--sheet 20261126] [--dept MD] [-o OUT]
    routing change-template OUT

The form (4-OE-0001-04 'Routing, Work Center, Packing update request') has two header rows: a
'Before' / 'After' label row above 'No. | Material | Resource | Tool | Capacity | Unit | ME (%) | ...'.
The importer writes a new flat file next to the form; the form itself is never changed.
Packing level / SPQ, MM Ratio, Length of Break, Maintenance and Print Queue are not routing: dropped.
"""
from pathlib import Path

from openpyxl import Workbook, load_workbook

from routing.core.clean import clean_string, clean_tool
from routing.core.excel import clean_path
from routing.model.enums import Action, Dept

CHANGE_SHEET = "Change"
TEMPLATE_COLUMNS = [
    "Action", "Dept", "Material", "Resource", "Tool", "After Resource", "After Tool", "group", "group counter",
    "Unit", "Before Capacity", "After Capacity", "Before Tool Cavity", "After Tool Cavity",
    "Before Efficiency", "After Efficiency", "Before Utilization", "After Utilization",
    "Sorting/ Lubricant", "Before Sorting Capacity", "After Sorting Capacity",
    "Expected Completion Date", "Changed Reason", "Form No."]
# form column (normalised) -> template name without the Before / After prefix
FORM_FIELDS = {"resource": "Resource", "tool": "Tool", "capacity": "Capacity", "unit": "Unit",
               "me": "Efficiency", "mu": "Utilization", "tool cavity": "Tool Cavity"}
FORM_TAIL = {"expected completion date": "Expected Completion Date", "changed reason": "Changed Reason"}


# ------------------------------------------------------------------ template
def write_template(path):
    """Empty change template (header row only)."""
    book = Workbook()
    book.active.title = CHANGE_SHEET
    book.active.append(TEMPLATE_COLUMNS)
    book.save(path)
    return Path(path)


# ------------------------------------------------------------------ import
def _norm(value):
    """'Resource\\n(Line/ Machine)' -> 'resource', 'MU (%) ' -> 'mu'."""
    return clean_string(value).split("\n")[0].split("(")[0].strip().lower()


def _find_header(sheet):
    """(header row, before column, after column) of a form sheet, or None."""
    for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 30)):
        names = [_norm(c.value) for c in row]
        if "no." in names and "material" in names and row[0].row > 1:
            labels = {_norm(c.value): c.column for c in sheet[row[0].row - 1] if _norm(c.value)}
            if "before" in labels and "after" in labels:
                return row[0].row, labels["before"], labels["after"]
    return None


def _data_rows(sheet, header):
    header_row = header[0]
    material_col = next(c.column for c in sheet[header_row] if _norm(c.value) == "material")
    rows = []
    for number in range(header_row + 1, sheet.max_row + 1):
        if not clean_string(sheet.cell(number, material_col).value):
            break
        rows.append(number)
    return rows


def form_sheet(book, sheet=None):
    """The form sheet with data: `sheet` when given, else the only sheet with request rows."""
    if sheet:
        if _find_header(book[sheet]) is None:
            raise ValueError(f"Sheet '{sheet}' has no 'Before' / 'After' header with No. and Material")
        return book[sheet]
    found = [book[n] for n in book.sheetnames
             if (h := _find_header(book[n])) is not None and _data_rows(book[n], h)]
    if len(found) != 1:
        names = ", ".join(s.title for s in found) or "none"
        raise ValueError(f"{len(found)} form sheets with request rows ({names}): pass --sheet")
    return found[0]


def read_form(path, sheet=None, dept=None):
    """Form rows -> list of template rows (dict column -> value)."""
    book = load_workbook(clean_path(path), data_only=True)
    ws = form_sheet(book, sheet)
    header_row, before_col, after_col = _find_header(ws)
    columns = {c.column: _norm(c.value) for c in ws[header_row] if _norm(c.value)}
    rows = []
    for number in _data_rows(ws, (header_row, before_col, after_col)):
        row = dict.fromkeys(TEMPLATE_COLUMNS)
        row.update({"Action": Action.CHANGE.value, "Dept": dept or ""})
        for col, name in columns.items():
            value = ws.cell(number, col).value
            if name == "material":
                row["Material"] = clean_string(value)
            elif name == "no.":
                row["Form No."] = value
            elif name in FORM_TAIL:
                row[FORM_TAIL[name]] = value
            elif name in FORM_FIELDS and col >= before_col:
                field = FORM_FIELDS[name]
                if field in ("Resource", "Tool"):
                    row[field if col < after_col else f"After {field}"] = clean_tool(value)
                elif field == "Unit":
                    row["Unit"] = row["Unit"] or clean_string(value)
                else:
                    row[f"{'Before' if col < after_col else 'After'} {field}"] = value
        rows.append(row)
    return rows


def import_form(path, output=None, sheet=None, dept=None):
    """Write the change template filled from the form; returns its path. Default output:
    '<form> - change.xlsx' next to the form."""
    if dept and Dept.parse(dept) is None:
        raise ValueError(f"Dept '{dept}' unknown (use {', '.join(d.value for d in Dept)})")
    rows = read_form(path, sheet, Dept.parse(dept).value if dept else None)
    output = Path(clean_path(output)) if output else Path(clean_path(path)).with_name(
        Path(clean_path(path)).stem + " - change.xlsx")
    book = Workbook()
    ws = book.active
    ws.title = CHANGE_SHEET
    ws.append(TEMPLATE_COLUMNS)
    for row in rows:
        ws.append([row[c] for c in TEMPLATE_COLUMNS])
    book.save(output)
    print(f"{len(rows)} change rows written to: {output}"
          + ("" if dept else " (fill the Dept column before run-change)"))
    return output
