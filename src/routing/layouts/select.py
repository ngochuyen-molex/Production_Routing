"""Which layout a row uses, the values it types, and whether a routing fits as copy source."""
from dataclasses import dataclass

from routing.layouts.catalog import (CAPACITY, CAPACITY_X_CAVITY, KEEP, LAYOUTS, RESOURCE,
                                     SORTING, SORTING_CAPACITY, TOOL)
from routing.model.enums import Dept
from routing.model.enums import OperationRole as Role

ROUTING_TEXT_LIMIT = 40                 # PLKO-KTEXT length
DESCRIPTION_SEPARATOR = " - "

FORMULAS = {                            # formula name -> value from (request, params)
    CAPACITY: lambda req, p: p.capacity,
    CAPACITY_X_CAVITY: lambda req, p: p.capacity_x_cavity,
    SORTING_CAPACITY: lambda req, p: p.sorting_capacity,
    "tool_cavity": lambda req, p: p.tool_cavity,
    "efficiency": lambda req, p: p.efficiency,
    "utilization": lambda req, p: p.utilization,
    "one": lambda req, p: 1,
}
WORK_CENTER_SOURCES = {
    RESOURCE: lambda req, p: req.resource,
    TOOL: lambda req, p: req.tool,
    SORTING: lambda req, p: p.sorting,
    KEEP: lambda req, p: "",
}


@dataclass(frozen=True)
class OperationValue:
    """What CreateRouting types into one row of the operation overview (layout + request)."""
    role: Role
    row: int
    work_center: str = ""       # "" = keep what the copy source has
    base_quantity: float | None = None
    details: tuple[tuple[str, object], ...] = ()   # (Operation Details field, value)


def layout_for(request):
    """Department + request features -> layout."""
    if request.dept is Dept.MD:
        return LAYOUTS["MD_SORTING" if request.params.sorting else "MD"]
    return LAYOUTS[request.dept.value]


def description(layout, request):
    """Routing description: the layout's parts joined with ' - ', blank parts (no tool, no
    sorting) left out, so 'PM2-A - 5052760989' and never 'PM2-A - 5052760989 - '.
    ValueError when longer than SAP allows."""
    values = {"resource": request.resource, "material": request.material, "tool": request.tool,
              "sorting": getattr(request.params, "sorting", "")}
    text = DESCRIPTION_SEPARATOR.join(values[p] for p in layout.description if values[p])
    if len(text) > ROUTING_TEXT_LIMIT:
        raise ValueError(f"Routing description longer than {ROUTING_TEXT_LIMIT}: '{text}'")
    return text


def operation_values(layout, request):
    """The layout filled with the request's values, in row order.
    Detail values SAP provides at run time (machine name, WC text) stay as their name."""
    params = request.params
    values = []
    for slot in layout.slots:
        details = []
        for field, source in slot.details:
            value = FORMULAS[source](request, params) if source in FORMULAS else source
            if value is not None:
                details.append((field, value))
        values.append(OperationValue(
            role=slot.role, row=slot.row,
            work_center=WORK_CENTER_SOURCES[slot.work_center](request, params),
            base_quantity=FORMULAS[slot.base_qty](request, params) if slot.base_qty else None,
            details=tuple(details)))
    return values


def missing_inputs(layout, request):
    """Request values the layout needs but the row does not have."""
    params, missing = request.params, []
    if layout.slot(Role.TOOL) and not request.tool:
        missing.append("Tool")
    if any(s.base_qty == CAPACITY_X_CAVITY for s in layout.slots) and not params.tool_cavity:
        missing.append("Tool Cavity")
    if layout.slot(Role.SORTING) and params.sorting_capacity is None:
        missing.append("Sorting/ Lubricant Capacity")
    return missing


def _describe(op):
    return f"{op.label} {op.control_key} {op.work_center}".strip()


def _row_problem(expected, op):
    """'' when the overview line `op` is what the template row expects, else what differs."""
    if op.label != expected.label or op.control_key != expected.control_key:
        return f"expected {expected.label} {expected.control_key}, found {_describe(op)}"
    work_center = op.work_center.upper()
    if expected.work_centers and work_center not in expected.work_centers:
        return f"{op.label} work center {op.work_center or 'blank'}, expected {' / '.join(expected.work_centers)}"
    if expected.prefix and not work_center.startswith(expected.prefix):
        return f"{op.label} work center {op.work_center or 'blank'}, expected {expected.prefix}..."
    return ""


def check_layout_fit(layout, routing, what="copy source"):
    """Problems when the routing's whole operation overview (main + sub-operations, SAP order) is
    not the layout's template, row by row: operation / sub-operation number, control key and the
    fixed work centers (TMC, XQA, YMHI, known packing). [] = fits. Values are typed on fixed rows,
    so any other shape would put them on the wrong operation (docs/operation_layouts.md).
    what: 'copy source' (CreateRouting) / 'routing' (ChangeRouting), only for the message."""
    name = f"{what} {routing.key} does not fit {layout.id}"
    rows = routing.overview()
    problems = [f"{name}: row {i} {p}" for i, (expected, op) in enumerate(zip(layout.template, rows))
                if (p := _row_problem(expected, op))]
    if len(rows) != len(layout.template):
        problems.insert(0, f"{name}: {len(rows)} rows, expected {len(layout.template)}")
    return problems


def overview_text(routing):
    """'0005 PP07 TMC | 0010 PPQM XQA | ...' for the Plan sheet."""
    return " | ".join(_describe(op) for op in routing.overview())
