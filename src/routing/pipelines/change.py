"""Run change requests (change template) in SAP and add the OpCenter cycle time columns.

    routing run-change FILE [--dry-run] [--rows 5-12] [--slow]

The change template is made by pipelines/change_import.py (import-change) or filled by hand.
"""
import pandas as pd

from routing.core.clean import clean_string, clean_tool
from routing.core.excel import clean_path
from routing.model.enums import Action
from routing.model.requests import InputError, request_from_row
from routing.opc.cycle_time import ideal_cycle_times
from routing.pipelines.workbook import RequestWorkbook

OPC_COLUMNS = ["OPC_CURRENT_CYCLE_TIME", "OPC_BEFORE_CYCLE_TIME", "OPC_AFTER_CYCLE_TIME", "OPC_CHECK"]


# ------------------------------------------------------------------ OpCenter cycle time
def _cycle_time_inputs(requests, side, efficiency_lookup, utilization_lookup):
    """Series for opc/cycle_time.ideal_cycle_times from the Before / After values of the requests."""
    values = [getattr(r.params, side) for r in requests]
    index = range(len(requests))
    number = lambda name: pd.Series([getattr(v, name) for v in values], index=index, dtype="Float64")
    resource = pd.Series([r.resource for r in requests], index=index)
    cavity = number("tool_cavity").fillna(1)
    multiplier = cavity.where(pd.Series([r.params.unit_is_shot for r in requests], index=index), 1)
    return dict(dept=pd.Series([r.dept.value for r in requests], index=index),
                tool=pd.Series([r.tool for r in requests], index=index),
                capacity=number("capacity"), capacity_multiplier=multiplier,
                efficiency=number("efficiency"), utilization=number("utilization"),
                resource_efficiency=resource.map(efficiency_lookup).astype("Float64"),
                resource_utilization=resource.map(utilization_lookup).astype("Float64"))


def _current_cycle_time(existing, request):
    """mlxIdealCycleTime in OpCenter for material + resource (+ tool). The ERP route
    ('<material>-<group counter>') only picks between several matches: on a dry run the group
    counter is not in the file yet."""
    if existing.empty:
        return None
    rows = existing[(existing["Name"].map(clean_string) == request.material)
                    & (existing["Resource"].map(clean_string) == request.resource)]
    tools = rows["ToolPlan"].map(clean_tool)
    rows = rows[tools == request.tool] if request.tool and (tools == request.tool).any() else rows[tools == ""]
    if request.key and len(rows) > 1:
        counter = request.key.counter
        route = request.material if counter in ("", "1") else f"{request.material}-{counter}"
        rows = rows[rows["mlxERPRoute"].map(clean_tool) == route]
    values = pd.to_numeric(rows["mlxIdealCycleTime"], errors="coerce").dropna().unique()
    return int(values[0]) if len(values) == 1 else None


def opc_check(current, before, after):
    if before is None or after is None:
        return "no cycle time (Dept / capacity)"
    if current is None:
        return "not in OpCenter"
    if current == after:
        return "already After"
    return "match" if current == before else f"current {current} ≠ before {before}"


def add_cycle_times(path, sheet=None, existing=None):
    """OPC_* columns on every change row: cycle time from the Before and After values (same formula,
    exclusions and efficiency file as opc add-tpm) and the current value in OpCenter.
    OpCenter is never updated. existing = TPM rows (tests); None = read from OpCenter."""
    from routing.opc import add_tpm

    book = RequestWorkbook(path, sheet=sheet)
    requests = []
    for number, values in book.rows():
        try:
            request = request_from_row(number, values)
        except InputError:
            continue
        if request.action is Action.CHANGE:
            requests.append(request)
    if not requests:
        return book.path
    efficiency_lookup, utilization_lookup = add_tpm.load_efficiency_lookup()
    before = ideal_cycle_times(**_cycle_time_inputs(requests, "before", efficiency_lookup, utilization_lookup))[0]
    after = ideal_cycle_times(**_cycle_time_inputs(requests, "after", efficiency_lookup, utilization_lookup))[0]
    if existing is None:
        try:
            existing = add_tpm.fetch_existing_tool_plan_matrix(sorted({r.material for r in requests}))
        except Exception as error:          # OpCenter not reachable: the cycle times are still written
            print(f"OpCenter not read: {error}")
    for i, request in enumerate(requests):
        row = request.excel_row
        if request.resource.upper() in add_tpm.EXCLUDED_RESOURCES:
            book.write(row, "OPC_CHECK", "resource excluded from OpCenter")
            continue
        b = None if pd.isna(before.iloc[i]) else int(round(before.iloc[i]))
        a = None if pd.isna(after.iloc[i]) else int(round(after.iloc[i]))
        # request.key: group / group counter of the file, or written there by run-change
        current = _current_cycle_time(existing, request) if existing is not None else None
        book.write(row, OPC_COLUMNS[0], current)
        book.write(row, OPC_COLUMNS[1], b)
        book.write(row, OPC_COLUMNS[2], a)
        book.write(row, OPC_COLUMNS[3], opc_check(current, b, a) if existing is not None
                   else "OpCenter not read")
    return book.save()


def run_change(path, rows=None, dry_run=False, slow=False, sheet=None):
    """Plan + run the change rows (routing phase only), then add the OpCenter cycle time columns."""
    from routing.pipelines.run import run

    path = clean_path(path)
    summary = run(path, phases=("routing",), only=Action.CHANGE, rows=rows, dry_run=dry_run, slow=slow,
                  sheet=sheet)
    add_cycle_times(path, sheet=sheet)
    return summary
