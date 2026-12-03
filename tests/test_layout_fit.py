"""Strict layout check: the whole operation overview must be the layout's template
(docs/operation_layouts.md). Real examples from Snowflake / SAP 2026-12-03. No SAP, no Snowflake."""
import pandas as pd
import pytest

from routing.layouts import select as layouts
from routing.model.entities import Operation, Routing, RoutingKey, RoutingValues
from routing.model.requests import request_from_row
from routing.pipelines import run as runner
from routing.resolve import routings as resolve
from routing.steps import routing as routing_steps
from test_routing_run import FakeContext, create_row, plan_steps

# (op, sop, control key, work center) in SAP overview order, as in the appendix A examples
EXAMPLES = {
    "AS": ("559171230", "A5591712", "99", [("0010", "", "PPQM", "XQA"), ("0020", "", "PP01", "A55917-4"),
                                            ("0030", "", "PP94", "AS_PKGA")]),
    "PLT": ("1726923061", "P7269230", "23", [("0010", "", "PPQM", "XQA"), ("0020", "", "PP01", "PM5-B"),
                                              ("0030", "", "PP94", "OPMINS")]),
    "STP": ("5034810099", "S0348100", "19", [("0005", "", "PP07", "TMC"), ("0010", "", "PPQM", "XQA"),
                                              ("0020", "", "PP01", "SB25-1B5"), ("0020", "0010", "PPSB", "D503481C"),
                                              ("0030", "", "PP94", "OOOMINS")]),
    "MD": ("559171200", "M5591712", "99", [("0005", "", "PP07", "TMC"), ("0010", "", "PPQM", "XQA"),
                                            ("0020", "", "PP01", "MF50-01"), ("0020", "0010", "PPSB", "L55917#4"),
                                            ("0030", "", "PP94", "OMINS")]),
    "MD_SORTING": ("5052760589", "M0527605", "9", [("0005", "", "PP07", "TMC"), ("0010", "", "PPQM", "XQA"),
                                                    ("0020", "", "PP01", "MF15-17"), ("0020", "0010", "PPSB", "L505276A"),
                                                    ("0030", "", "PP96", "YMHI-1"), ("0040", "", "PP94", "OMINS")]),
}


def make(material, group, counter, rows, description="x"):
    """Routing from overview rows (op, sop, ctrl, wc); shuffled on purpose: overview() sorts."""
    ops = [Operation(sop, ctrl, wc, parent=op) if sop else Operation(op, ctrl, wc) for op, sop, ctrl, wc in rows]
    return Routing(RoutingKey(material, group, counter), description, "4", operations=tuple(reversed(ops)))


def example(layout_id, rows=None):
    material, group, counter, base = EXAMPLES[layout_id]
    return make(material, group, counter, base if rows is None else rows)


def edit(rows, index, new=None):
    rows = list(rows)
    if new is None:
        rows.pop(index)
    else:
        rows[index] = new
    return rows


# ---------------------------------------------------------------- the five templates
@pytest.mark.parametrize("layout_id", list(EXAMPLES))
def test_real_example_fits_its_layout_and_only_its_layout(layout_id):
    routing = example(layout_id)
    assert layouts.check_layout_fit(layouts.LAYOUTS[layout_id], routing) == []
    others = {"AS": "PLT", "PLT": "AS", "STP": "MD", "MD": "STP"}       # same rows, other packing
    for other in layouts.LAYOUTS:
        if other not in (layout_id, others.get(layout_id)):
            assert layouts.check_layout_fit(layouts.LAYOUTS[other], routing), other


def test_overview_order_puts_the_sub_operation_under_its_parent():
    labels = [op.label for op in example("MD_SORTING").overview()]
    assert labels == ["0005", "0010", "0020", "0020/0010", "0030", "0040"]
    assert layouts.overview_text(example("STP")).startswith("0005 PP07 TMC | 0010 PPQM XQA | 0020 PP01 SB25-1B5 | 0020/0010 PPSB")


MD_ROWS = EXAMPLES["MD"][3]
MISFITS = {
    "no mold sub-operation": (edit(MD_ROWS, 3), "4 rows, expected 5"),
    "sub-operation under 0030": (edit(MD_ROWS, 3, ("0030", "0010", "PPSB", "L55917#4")),
                                 "row 3 expected 0020/0010 PPSB, found 0030 PP94"),
    "no 0005 setup": (edit(MD_ROWS, 0), "4 rows, expected 5"),
    "extra operation": (MD_ROWS + [("0040", "", "PP94", "OMINS")], "6 rows, expected 5"),
    "wrong control key": (edit(MD_ROWS, 2, ("0020", "", "MC01", "HANARL")), "row 2 expected 0020 PP01, found 0020 MC01 HANARL"),
    "trial final ZP04": (edit(MD_ROWS, 4, ("0030", "", "ZP04", "OMINS")), "row 4 expected 0030 PP94, found 0030 ZP04 OMINS"),
    "setup not TMC": (edit(MD_ROWS, 0, ("0005", "", "PP07", "XYZ")), "row 0 0005 work center XYZ, expected TMC"),
    "unknown packing": (edit(MD_ROWS, 4, ("0030", "", "PP94", "AS_PKGA")), "row 4 0030 work center AS_PKGA, expected OMINS / OMMINS"),
}


@pytest.mark.parametrize("case", list(MISFITS))
def test_md_misfits(case):
    rows, message = MISFITS[case]
    problems = layouts.check_layout_fit(layouts.LAYOUTS["MD"], example("MD", rows))
    assert problems and message in problems[0], problems


def test_sorting_row_must_be_ymhi_and_assembly_variants_never_fit():
    rows = edit(EXAMPLES["MD_SORTING"][3], 4, ("0030", "", "PP96", "OMINS"))
    assert "expected YMHI..." in layouts.check_layout_fit(layouts.LAYOUTS["MD_SORTING"], example("MD_SORTING", rows))[0]
    hifix = make("5013750390", "A0137503", "59", [("0010", "", "PPQM", "XQA"), ("0020", "", "MP03", "C_AUTO"),
                                                  ("0030", "", "MP03", "C_RN"), ("0040", "", "MC01", "C_RE"),
                                                  ("0050", "", "PP94", "AS_PKG")])
    assert layouts.check_layout_fit(layouts.LAYOUTS["AS"], hifix)[0].endswith("5 rows, expected 3")
    hanarl = make("5047535179", "M0475351", "55", [("0010", "", "PPQM", "XQA"), ("0020", "", "MC01", "HANARL"),
                                                   ("0030", "", "PP94", "OMINS")])
    assert layouts.check_layout_fit(layouts.LAYOUTS["MD"], hanarl)[0].endswith("3 rows, expected 5")


# ---------------------------------------------------------------- what is typed, per layout
FULL = {"Capacity": 100, "Tool Cavity": 4, "Efficiency": 0.9, "Utilization": 0.8}
TYPED = {   # layout -> {row: (overview base qty, Operation Details base qty)}
    "AS": {1: (100, None), 2: (100, None)},
    "PLT": {1: (100, None), 2: (100, None)},
    "STP": {2: (None, 100), 3: (None, 100), 4: (400, None)},
    "MD": {2: (None, 100), 3: (None, 100), 4: (400, None)},
    "MD_SORTING": {2: (None, 100), 3: (None, 100), 4: (5000, None), 5: (400, None)},
}


@pytest.mark.parametrize("layout_id", list(TYPED))
def test_capacity_lands_on_the_template_rows(layout_id):
    dept = "MD" if layout_id.startswith("MD") else layout_id
    extra = {"Sorting/ Lubricant": "YMHI-1", "Sorting/ Lubricant Capacity": 5000} if layout_id == "MD_SORTING" else {}
    request = request_from_row(2, create_row(Dept=dept, **FULL, **extra))
    layout = layouts.LAYOUTS[layout_id]
    typed = {v.row: (v.base_quantity, dict(v.details).get("base_qty")) for v in layouts.operation_values(layout, request)}
    assert typed == TYPED[layout_id]
    overview = example(layout_id).overview()
    roles = {"PP01": "machine", "PPSB": "tool", "PP96": "sorting", "PP94": "final"}
    for slot in layout.slots:                          # every typed row is the operation it is meant for
        assert roles[overview[slot.row].control_key] == slot.role.value.replace("production", "machine")


# ---------------------------------------------------------------- Create / Change gate
def test_create_copy_from_that_does_not_fit_is_skipped():
    md = example("MD")
    bad = make(md.key.material, "M5591712", "98", edit(MD_ROWS, 3))
    ctx = FakeContext({md.key.material: [md, bad]})
    row = plan_steps(create_row(Material=md.key.material, Resource="MF50-02", COPY_FROM_GROUP="M5591712",
                                COPY_FROM_GC="98"), ctx)
    assert row.plan.skip["CreateRouting"] == "copy source M5591712/98 does not fit MD: 4 rows, expected 5"
    assert row.plan.warnings[0].startswith("COPY_FROM M5591712/98: 0005 PP07 TMC")
    auto = plan_steps(create_row(Material=md.key.material, Resource="MF50-02"), ctx)
    assert auto.plan.copy_from.key.counter == "99"     # the fitting one, never the newer misfit


def test_create_skips_when_only_misfits_exist():
    bad = example("MD", edit(MD_ROWS, 3))
    row = plan_steps(create_row(Material=bad.key.material, Resource="MF50-02"), FakeContext({bad.key.material: [bad]}))
    assert row.plan.skip["CreateRouting"].endswith("(status 4, not flagged, layout MD)")


def change_values_row(material, resource, tool, **extra):
    row = {"Action": "Change", "Dept": "MD", "Material": material, "Resource": resource, "Tool": tool,
           "Unit": "Shot/H", "Before Capacity": 837, "After Capacity": 720, "Before Tool Cavity": 8,
           "After Tool Cavity": 8, "group": "M0527605", "group counter": "9"}
    row.update(extra)
    return row


def test_change_checks_the_whole_layout_and_the_tool_before_any_sap_call(monkeypatch):
    target = example("MD_SORTING")
    values = {target.key: RoutingValues(837, 8, 0.975, 0.85, 100000, 6696)}

    def planned(routing, **extra):
        ctx = FakeContext({target.key.material: [routing]})
        ctx._values = {target.key.material: values}
        row = runner.RowState(request=request_from_row(2, change_values_row(target.key.material, "MF15-17", "L505276A", **extra)))
        routing_steps.ChangeRouting().plan(row, ctx)
        return row.plan

    assert "ChangeRouting" not in planned(target).skip
    wrong_tool = planned(target, Tool="L505276Z", **{"After Tool": "L505276Z"})
    assert wrong_tool.skip["ChangeRouting"] == "routing M0527605/9 tool is L505276A, not L505276Z"
    no_mold = planned(example("MD_SORTING", edit(EXAMPLES["MD_SORTING"][3], 3)))
    assert no_mold.skip["ChangeRouting"] == "routing M0527605/9 does not fit MD_SORTING: 5 rows, expected 6"


# ---------------------------------------------------------------- loader
def test_loader_reads_sub_operations_per_counter():
    columns = ["MATNR", "ROUTING_GROUP", "GROUP_COUNTER", "ROUTING_DESCRIPTION", "ROUTING_STATUS", "DELETION_FLAG",
               "OPERATION_NUMBER", "CONTROL_KEY", "WORK_CENTER", "BASE_QUANTITY", "NODE", "PARENT_NODE",
               "PARENT_OPERATION"]
    mat = "000000005052760589"
    rows = [  # shuffled, two counters of one group; only counter 09 has the mold
        (mat, "M0527605", "09", "d", "4", " ", "0010", "PPSB", "L505276A", 837.0, "52", "51", "0020"),
        (mat, "M0527605", "09", "d", "4", " ", "0040", "PP94", "OMINS", 6696.0, "54", "", ""),
        (mat, "M0527605", "10", "d", "4", " ", "0020", "PP01", "MF15-18", 900.0, "61", "", ""),
        (mat, "M0527605", "09", "d", "4", " ", "0020", "PP01", "MF15-17", 837.0, "51", "", ""),
        (mat, "M0527605", "09", "d", "4", " ", "0030", "PP96", "YMHI-1", 100000.0, "53", "", ""),
        (mat, "M0527605", "09", "d", "4", " ", "0005", "PP07", "TMC", 1.0, "49", "", ""),
        (mat, "M0527605", "09", "d", "4", " ", "0010", "PPQM", "XQA", 1.0, "50", "", ""),
    ]
    found = {r.key.counter: r for r in resolve.routings_from_operations(pd.DataFrame(rows, columns=columns))["5052760589"].routings}
    nine = found["9"]
    assert [op.label for op in nine.overview()] == ["0005", "0010", "0020", "0020/0010", "0030", "0040"]
    assert layouts.check_layout_fit(layouts.LAYOUTS["MD_SORTING"], nine) == []
    assert nine.work_centers() == ["TMC", "XQA", "MF15-17", "YMHI-1", "OMINS"]     # tool is not a resource
    assert [op.label for op in found["10"].overview()] == ["0020"]                 # no mold from counter 09
