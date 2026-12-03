"""One OperationLayout per production workflow type.

Rows / fields from the UiPath department files (docs/uipath_flows.md 4.1, 4.2). Rows are the
0-based visible rows of the operation overview: 0 = 0005, 1 = 0010, 2 = 0020, ... as in the
5052760989 screenshot (2 = machine, 3 = tool sub-operation, 4 = next operation).
VERIFIED = False until one routing per layout was created from Python and checked in SAP.
"""
from dataclasses import dataclass

from routing.model.enums import OperationRole as Role

# where a work center value comes from
RESOURCE, TOOL, SORTING, KEEP = "resource", "tool", "sorting", "keep"
# base quantity formulas, see layouts/select.py:FORMULAS
CAPACITY, CAPACITY_X_CAVITY, SORTING_CAPACITY = "capacity", "capacity_x_cavity", "sorting_capacity"
# special values for Operation Details
MACHINE_NAME, WORK_CENTER_TEXT = "machine_name", "work_center_text"


@dataclass(frozen=True)
class OperationSlot:
    role: Role
    row: int
    work_center: str = KEEP                 # RESOURCE / TOOL / SORTING / KEEP (copy source value)
    base_qty: str | None = None             # overview base quantity formula, None = not typed
    details: tuple[tuple[str, str], ...] = ()   # (detail field, formula or special value)


@dataclass(frozen=True)
class RowTemplate:
    """One line of the operation overview a routing must have to fit the layout
    (docs/operation_layouts.md). work_centers: allowed values, () = any (machine / tool, typed or
    checked against the request); prefix: work center must start with it (YMHI-1, YMHI-9, ...)."""
    label: str                              # '0020' main operation, '0020/0010' sub-operation
    control_key: str
    work_centers: tuple[str, ...] = ()
    prefix: str = ""


@dataclass(frozen=True)
class OperationLayout:
    id: str
    description: tuple[str, ...]            # routing description parts, joined with " - "; blank parts left out
    slots: tuple[OperationSlot, ...]
    allocate_components: bool = True
    verified: bool = False
    template: tuple[RowTemplate, ...] = ()  # the whole overview, row 0 first (layouts/select.check_layout_fit)

    def slot(self, role):
        return next((s for s in self.slots if s.role is role), None)

    def roles(self):
        return [s.role for s in self.slots]

    def slots_with_capacity(self):
        """Slots whose base quantity carries the capacity (used by a future ChangeCapacity)."""
        return [s for s in self.slots
                if s.base_qty in (CAPACITY, CAPACITY_X_CAVITY) or any(f == "base_qty" for f, _ in s.details)]


# Operation Details of the machine / tool line (STP and MD)
_LINE_DETAILS = (("base_qty", CAPACITY), ("cavity", "tool_cavity"),
                 ("efficiency", "efficiency"), ("utilization", "utilization"))

# Whole overview per layout, from Snowflake 2026-12-03 (docs/operation_layouts.md). Packing work
# centers: only the variants seen on that shape; a rare other one (e.g. OAINS) = skip for review.
_SETUP = RowTemplate("0005", "PP07", ("TMC",))
_INSPECTION = RowTemplate("0010", "PPQM", ("XQA",))
_MACHINE = RowTemplate("0020", "PP01")
_TOOL = RowTemplate("0020/0010", "PPSB")
_FLAT = (_INSPECTION, _MACHINE)                         # AS / PLT rows 0-1
_LINE = (_SETUP, _INSPECTION, _MACHINE, _TOOL)          # STP / MD rows 0-3

LAYOUTS = {
    "AS": OperationLayout(
        "AS", ("resource", "material"),
        (OperationSlot(Role.PRODUCTION, 1, RESOURCE, CAPACITY),
         OperationSlot(Role.FINAL, 2, KEEP, CAPACITY)),
        template=_FLAT + (RowTemplate("0030", "PP94", ("AS_PKGA",)),)),
    "PLT": OperationLayout(
        "PLT", ("resource", "material", "tool"),             # tool optional: plating often has none
        (OperationSlot(Role.PRODUCTION, 1, RESOURCE, CAPACITY),
         OperationSlot(Role.FINAL, 2, KEEP, CAPACITY)),
        allocate_components=False,           # plating needs a new BOM (architecture.md 4.1)
        template=_FLAT + (RowTemplate("0030", "PP94", ("OPMINS",)),)),
    "STP": OperationLayout(
        "STP", ("resource", "material", "tool"),
        (OperationSlot(Role.PRODUCTION, 2, RESOURCE, details=_LINE_DETAILS),
         OperationSlot(Role.TOOL, 3, TOOL, details=(("op_text", WORK_CENTER_TEXT),) + _LINE_DETAILS),
         OperationSlot(Role.FINAL, 4, KEEP, CAPACITY_X_CAVITY)),
        template=_LINE + (RowTemplate("0030", "PP94", ("OOOMINS", "OOOOMINS")),)),
    "MD": OperationLayout(
        "MD", ("resource", "material", "tool"),
        (OperationSlot(Role.PRODUCTION, 2, RESOURCE,
                       details=(("op_text", MACHINE_NAME),) + _LINE_DETAILS + (("setup", "one"),)),
         OperationSlot(Role.TOOL, 3, TOOL, details=(("op_text", WORK_CENTER_TEXT),) + _LINE_DETAILS),
         OperationSlot(Role.FINAL, 4, KEEP, CAPACITY_X_CAVITY)),
        template=_LINE + (RowTemplate("0030", "PP94", ("OMINS", "OMMINS")),)),
    "MD_SORTING": OperationLayout(
        "MD_SORTING", ("resource", "tool", "sorting"),
        (OperationSlot(Role.PRODUCTION, 2, RESOURCE,
                       details=(("op_text", MACHINE_NAME),) + _LINE_DETAILS + (("setup", "one"),)),
         OperationSlot(Role.TOOL, 3, TOOL, details=(("op_text", WORK_CENTER_TEXT),) + _LINE_DETAILS),
         OperationSlot(Role.SORTING, 4, SORTING, SORTING_CAPACITY),
         OperationSlot(Role.FINAL, 5, KEEP, CAPACITY_X_CAVITY)),
        template=_LINE + (RowTemplate("0030", "PP96", prefix="YMHI"),
                          RowTemplate("0040", "PP94", ("OMINS",)))),
}
