"""Change requests: ChangeRouting plan / run, OpCenter cycle time columns. No SAP, no Snowflake."""
import pandas as pd
import pytest
from openpyxl import load_workbook

from routing.model.entities import RoutingKey, RoutingValues
from routing.model.enums import Status
from routing.model.requests import InputError, request_from_row
from routing.pipelines import change, recipes, run as runner
from routing.steps import routing as routing_steps
from test_routing_run import MAT, MOLD, MOLD_LUBE, FakeContext, routing

KEY = RoutingKey(MAT, "M0527609", "15")
SAP_BEFORE = RoutingValues(capacity=837, tool_cavity=8, efficiency=0.975, utilization=0.85, final_qty=6696)


def change_row(**extra):
    row = {"Action": "Change", "Dept": "MD", "Material": MAT, "Resource": "MF15-17", "Tool": "L505276A",
           "Unit": "Shot/H", "Before Capacity": 837, "After Capacity": 720, "Before Tool Cavity": 8,
           "After Tool Cavity": 8, "Before Efficiency": 0.975, "After Efficiency": 0.975,
           "Before Utilization": 0.85, "After Utilization": 0.85}
    row.update(extra)
    return row


class ChangeContext(FakeContext):
    def __init__(self, routings, values, **kw):
        super().__init__({MAT: routings}, **kw)
        self._values = {MAT: values}


def plan(values, routings=None, sap_values=None):
    ctx = ChangeContext(routings or [routing("15", "MF15-17 - L505276A", MOLD)],
                        {KEY: sap_values or SAP_BEFORE})
    row = runner.RowState(request=request_from_row(2, values))
    for step in recipes.steps_for(row):
        row.plan.steps.append(step.name)
        step.plan(row, ctx)
    return row, ctx


# ---------------------------------------------------------------- request
def test_change_request_blank_after_keeps_before_and_unit():
    request = request_from_row(2, change_row(**{"After Tool Cavity": None, "Unit": "pcs/h"}))
    assert request.params.after.tool_cavity == 8 and request.params.after.capacity == 720
    assert request.params.unit_is_shot is False
    with pytest.raises(InputError, match="After Capacity"):
        request_from_row(2, change_row(**{"After Capacity": None, "Before Capacity": None}))
    with pytest.raises(InputError, match="Unit"):
        request_from_row(2, change_row(Unit="kg"))


# ---------------------------------------------------------------- plan
def test_change_plan_ready_when_before_matches_sap():
    row, _ = plan(change_row())
    assert row.plan.steps == ["ChangeRouting"] and row.key == KEY and row.plan.layout == "MD"
    assert "ChangeRouting" not in row.plan.skip


def test_change_plan_skips_before_mismatch():
    row, _ = plan(change_row(**{"Before Capacity": 900}))
    assert row.plan.skip["ChangeRouting"] == "before capacity 900 ≠ SAP 837; final qty 7200 ≠ SAP 6696"
    eff, _ = plan(change_row(**{"Before Efficiency": 0.95, "After Efficiency": 0.95}))
    assert eff.plan.skip["ChangeRouting"] == "before ME 0.95 ≠ SAP 0.975"


def test_change_plan_skips_resource_change_layout_misfit_and_no_change():
    moved, _ = plan(change_row(**{"After Resource": "MF15-20"}))
    assert moved.plan.skip["ChangeRouting"].startswith("resource / tool change not supported yet")
    misfit, _ = plan(change_row(), routings=[routing("15", "MF15-17 - L505276A",
                                                     [op for op in MOLD if op[1] != "PP94"])])
    assert misfit.plan.skip["ChangeRouting"] == "routing M0527609/15 does not fit MD: 4 rows, expected 5"
    same, _ = plan(change_row(**{"After Capacity": 837}))
    assert same.plan.skip["ChangeRouting"] == "nothing to change (After = Before)"
    done, _ = plan(change_row(), sap_values=RoutingValues(720, 8, 0.975, 0.85, final_qty=5760))
    assert done.plan.skip["ChangeRouting"] == "already changed M0527609/15"
    missing, _ = plan(change_row(Resource="MF15-99", **{"After Resource": "MF15-99"}))
    assert missing.plan.skip["ChangeRouting"] == "routing not found"


def test_change_layout_sorting_shape_comes_from_the_routing():
    lube = routing("15", "MF15-17 - L505276A - YMHI-1",
                   [("0005", "PP07", "TMC"), ("0010", "PPQM", "XQA"), ("0020", "PP01", "MF15-17"),
                    ("0010", "PPSB", "L505276A", "0020"), ("0030", "PP96", "YMHI-1"), ("0040", "PP94", "OMINS")])
    row, _ = plan(change_row(), routings=[lube])
    assert row.plan.layout == "MD_SORTING" and "ChangeRouting" not in row.plan.skip
    values = routing_steps.change_values(routing_steps.change_layout(row.request, lube), row.request,
                                         row.request.params.after)
    assert [v.row for v in values] == [2, 3, 5]          # sorting row 4: no Sorting Capacity -> not typed


# ---------------------------------------------------------------- run
def test_change_run_types_only_capacity_values_and_saves(monkeypatch):
    from routing.sap import elements as el
    from routing.sap.session import SapSession
    from test_routing_run import FakeSap

    row, ctx = plan(change_row())
    ctx._sap = SapSession(FakeSap({"wnd[0]": "", el.STATUS_BAR: "", el.OPERATION_TABLE: ""}))
    calls = []
    monkeypatch.setattr(routing_steps.ca02, "open_routing", lambda sap, key, size, plant: calls.append(("open", key)) or "")
    monkeypatch.setattr(routing_steps.operations, "set_base_quantity", lambda sap, r, v: calls.append(("qty", r, v)))
    monkeypatch.setattr(routing_steps.operations, "set_details", lambda sap, r, v: calls.append(("details", r, v)))
    monkeypatch.setattr(routing_steps.ca02, "save", lambda sap, what: calls.append(("save",)) or "Routing saved")
    monkeypatch.setattr(routing_steps.operations, "set_work_center",
                        lambda *a: pytest.fail("a change never types a work center"))

    result = routing_steps.ChangeRouting().run(row, ctx)
    assert result.status is Status.DONE
    assert result.message == "M0527609/15 capacity 837 -> 720. Routing saved"
    assert calls[0] == ("open", KEY) and calls[-1] == ("save",)
    assert ("qty", 4, 5760) in calls                                     # final = 720 x 8
    line = [("base_qty", 720), ("cavity", 8), ("efficiency", 0.975), ("utilization", 0.85)]
    assert ("details", 2, line) in calls and ("details", 3, line) in calls   # no op text, no setup


# ---------------------------------------------------------------- OpCenter cycle time columns
def test_cycle_time_columns(tmp_path, monkeypatch):
    from routing.opc import add_tpm
    from test_routing_run import write_book

    path = tmp_path / "change.xlsx"
    write_book(path, [change_row()])
    monkeypatch.setattr(add_tpm, "load_efficiency_lookup", lambda: ({}, {}))
    existing = pd.DataFrame([{"Name": MAT, "Resource": "MF15-17", "ToolPlan": "L505276A",
                              "mlxIdealCycleTime": 6529, "mlxERPRoute": f"{MAT}-15"}])
    change.add_cycle_times(path, existing=existing)
    ws = load_workbook(path).active
    header = {c.value: c.column for c in ws[1]}
    got = {name: ws.cell(2, header[name]).value for name in change.OPC_COLUMNS}
    assert got == {"OPC_CURRENT_CYCLE_TIME": 6529,                                     # from OpCenter, as is
                   "OPC_AFTER_CYCLE_TIME": 5616}                                       # 720 x 8 x 0.975
    assert "OPC_BEFORE_CYCLE_TIME" not in header and "OPC_CHECK" not in header

    other = pd.concat([existing, existing.assign(mlxIdealCycleTime=7000, mlxERPRoute=f"{MAT}-16")])
    change.add_cycle_times(path, existing=other)                 # two values, no group counter to pick one
    assert load_workbook(path).active.cell(2, header["OPC_CURRENT_CYCLE_TIME"]).value == "several values"
    change.add_cycle_times(path, existing=existing.iloc[0:0])
    assert load_workbook(path).active.cell(2, header["OPC_CURRENT_CYCLE_TIME"]).value == "not found"
