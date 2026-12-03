"""Routing phase: create (CA01), inactivate and change (CA02) routings."""
from dataclasses import replace

from routing.layouts import select as layouts
from routing.layouts.catalog import CAPACITY_X_CAVITY, MACHINE_NAME
from routing.model.entities import Routing, RoutingKey, RoutingValues, is_trial_resource
from routing.model.enums import Action, Dept
from routing.model.enums import OperationRole as Role
from routing.model.result import StepResult
from routing.sap import elements as el
from routing.sap.screens import ca01, ca02, operations
from routing.sap.session import SapError
from routing.steps.base import Step

CREATE_STATUS = "4"         # production / released (README.md Background, decisions)


def matching_routings(row, routings):
    """Routings the row means: the given group / counter, else the shared rule of
    checks/routing_condition (Routing.matches: resource = work center, tool / sorting in the text)."""
    request = row.request
    if request.key:
        found = routings.get(request.key)
        return [found] if found else []
    sorting = getattr(request.params, "sorting", "")
    return routings.matching(request.resource, request.tool, sorting)


def single_routing(row, routings):
    """(routing, None) when the row means exactly one routing, else (None, reason to skip).
    Several active matches are never guessed (PLT has no tool to tell them apart)."""
    candidates = matching_routings(row, routings)
    active = [r for r in candidates if not r.deleted]
    if len(active) > 1:
        keys = ", ".join(str(r.key) for r in active)
        return None, f"{len(active)} routings match ({keys}), fill group / group counter"
    target = active[0] if active else (candidates[0] if candidates else None)
    if target is None:
        return None, "routing not found"
    return target, None


class CreateRouting(Step):
    """CA01: copy a routing of the same material, type the layout's values, status 4, save."""
    name, phase = "CreateRouting", "routing"

    def applies(self, row):
        return row.request.action is Action.CREATE

    def plan(self, row, ctx):
        request, plan = row.request, row.plan
        routings = ctx.routings(request.material)

        existing = next(iter(matching_routings(row, routings)), None)
        if existing is not None:
            row.key, plan.target = existing.key, existing    # later phases use the existing routing
            plan.skip[self.name] = (f"routing inactive {existing.key}, untick the deletion flag"
                                    if existing.deleted else f"routing already exists {existing.key}")
            return

        layout = layouts.layout_for(request)
        plan.layout = layout.id
        missing = layouts.missing_inputs(layout, request)
        if missing:
            plan.skip[self.name] = f"missing {', '.join(missing)} for layout {layout.id}"
            return
        try:
            layouts.description(layout, request)
        except ValueError as error:
            plan.skip[self.name] = str(error)
            return

        needs_sorting = bool(request.params.sorting)
        shape = "with a YMHI sorting step" if needs_sorting else "without a YMHI sorting step"
        kind = "trial routing" if is_trial_resource(request.resource) else "normal (not TRIAL) routing"
        if request.copy_from:                            # the user's choice in COPY_FROM_GROUP / _GC
            source = routings.get(request.copy_from)
            if source is None or not source.can_be_copied_for(request.resource):
                plan.skip[self.name] = (f"COPY_FROM {request.copy_from} "
                                        + ("not found" if source is None
                                           else f"must be a {kind}, status 4, not flagged"))
                return
            if source.has_sorting != needs_sorting:      # rows would shift: never copy the wrong shape
                plan.skip[self.name] = f"COPY_FROM {request.copy_from} must be a routing {shape}"
                return
            misfit = layouts.check_layout_fit(layout, source)
            if misfit:                                   # values would land on the wrong rows
                plan.skip[self.name] = misfit[0]
                plan.warnings.append(f"COPY_FROM {source.key}: {layouts.overview_text(source)}")
                return
        else:
            source = routings.copy_source(fits=lambda r: not layouts.check_layout_fit(layout, r),
                                          resource=request.resource, needs_sorting=needs_sorting,
                                          sorting=request.params.sorting)
            if source is None:
                plan.skip[self.name] = (f"no {kind} of this material to copy from {shape} "
                                        f"(status 4, not flagged, layout {layout.id})")
                return
        plan.copy_from = source
        if ("YMHI" in source.description.upper()) != source.has_sorting:
            plan.warnings.append(f"copy source {source.key}: name and operations disagree about YMHI "
                                 f"('{source.description}'); the operations were used")
        if not layout.verified:
            plan.warnings.append(f"layout {layout.id} not verified on SAP yet")

    def run(self, row, ctx):
        request, plan, sap = row.request, row.plan, ctx.sap
        layout = layouts.LAYOUTS[plan.layout]
        source = plan.copy_from.key

        ca01.start(sap, request.material, ctx.plant)
        ca01.choose_target_group(sap, source.group)
        note = ca01.choose_copy_source(sap, source, len(ctx.routings(request.material).routings), ctx.plant)
        # BOM popup while copying: the row's alt BOM, for ALL BOM the first active one
        ca01.choose_alt_bom(sap, request.params.alt_bom.number or next(iter(ctx.alt_boms(request.material)), 1))
        text = layouts.description(layout, request)
        group, counter = ca01.fill_header(sap, text, CREATE_STATUS)
        ca01.open_operations(sap)                # fills a missing setup (1 H) if SAP asks

        values = layouts.operation_values(layout, request)
        for value in values:
            if value.work_center:
                operations.set_work_center(sap, value.row, value.work_center)
        sap.enter()
        # SAP may ask for the setup here too (row 2 of add_routing_test, STP 5051070099, 2026-11-19)
        operations.fill_missing_setups(sap)
        sap.raise_on_error("work centers")
        if not sap.exists(el.OPERATION_TABLE):
            raise SapError(f"Operation overview not shown after the work centers ({sap.where()})")
        for value in values:
            if value.base_quantity is not None:
                operations.set_base_quantity(sap, value.row, value.base_quantity)
        for value in values:
            if value.details:
                details = [(field, operations.machine_name(sap, value.row) if v == MACHINE_NAME else v)
                           for field, v in value.details]
                operations.set_details(sap, value.row, details)

        message = ca02.save(sap, f"routing {group}/{counter}")
        row.key = RoutingKey(request.material, group, counter)
        # not in Snowflake yet: later phases (components, pv) use this in-memory routing
        row.plan.target = Routing(row.key, text, CREATE_STATUS)
        text_done = f"{row.key} copied from {source}" + (f" ({note})" if note else "")
        return StepResult.done(f"{text_done}. {message}" if message else text_done)


class InactivateRouting(Step):
    """CA02: open the routing by group + counter, Header: deletion flag + status 1, save."""
    name, phase = "InactivateRouting", "routing"

    def applies(self, row):
        return row.request.action is Action.DELETE

    def plan(self, row, ctx):
        target, reason = single_routing(row, ctx.routings(row.request.material))
        if target is None:
            row.plan.skip[self.name] = reason
            return
        row.key, row.plan.target = target.key, target
        if target.deleted:
            row.plan.skip[self.name] = f"already inactive {target.key}"

    def run(self, row, ctx):
        sap, key = ctx.sap, row.key
        size = ctx.routings(key.material).group_size(key.group)
        note = ca02.open_routing(sap, key, size, ctx.plant)
        ca02.open_header_details(sap)
        ca02.set_inactive(sap)
        message = ca02.save(sap, f"routing {key}")
        return StepResult.done(f"{key} inactive" + (f" ({note})" if note else "")
                               + (f". {message}" if message else ""))


# ------------------------------------------------------------ change (change template)
CHANGE_DETAILS = ("base_qty", "cavity", "efficiency", "utilization")    # never work center / texts / setup
TOLERANCE = 0.001                                                       # as checks/operation_values


def change_layout(request, target):
    """Layout of the routing to change. Molding sorting shape comes from the routing itself
    (YMHI step = MD_SORTING): the change form has no Sorting column."""
    if request.dept is Dept.MD:
        return layouts.LAYOUTS["MD_SORTING" if target.has_sorting else "MD"]
    return layouts.layout_for(request)


def change_values(layout, request, side):
    """What ChangeRouting types for `side` (ChangeValues): base quantities and the capacity
    Operation Details only; blank values (e.g. no sorting capacity) are not typed."""
    values = []
    for value in layouts.operation_values(layout, replace(request, params=side)):
        details = tuple((f, v) for f, v in value.details if f in CHANGE_DETAILS and v is not None)
        if value.base_quantity is not None or details:
            values.append(replace(value, work_center="", details=details))
    return values


def compared_values(layout, request, side):
    """{label: value} the layout types, from `side`; compared with SAP (RoutingValues)."""
    found = {}
    for value in change_values(layout, request, side):
        details = dict(value.details)
        if value.role is Role.PRODUCTION:
            found["capacity"] = details.get("base_qty", value.base_quantity)
            found["tool cavity"] = details.get("cavity")
            found["ME"] = details.get("efficiency")
            found["MU"] = details.get("utilization")
        elif value.role is Role.SORTING:
            found["sorting capacity"] = value.base_quantity
        elif value.role is Role.FINAL:
            found["final qty"] = value.base_quantity
    return {k: v for k, v in found.items() if v is not None}


def current_values(sap_values):
    return {"capacity": sap_values.capacity, "tool cavity": sap_values.tool_cavity, "ME": sap_values.efficiency,
            "MU": sap_values.utilization, "sorting capacity": sap_values.sorting_qty,
            "final qty": sap_values.final_qty}


def differences(expected, current):
    """['capacity 837 ≠ SAP 900', ...] for every expected value SAP does not have."""
    found = []
    for label, value in expected.items():
        actual = current.get(label)
        if actual is None or abs(actual - value) >= TOLERANCE:
            found.append(f"{label} {value:g} ≠ SAP {'blank' if actual is None else f'{actual:g}'}")
    return found


def target_mismatch(layout, request, target):
    """'' when the routing to change has the row's Resource on the machine row and its Tool on the
    tool sub-operation, else why not (also when group / group counter were given in the file)."""
    machine = target.operation(Role.PRODUCTION)
    if machine is None or machine.work_center != request.resource:
        return f"routing {target.key} machine is {machine.work_center if machine else 'missing'}, not {request.resource}"
    tool = target.operation(Role.TOOL)
    if layout.slot(Role.TOOL) and request.tool and (tool is None or tool.work_center != request.tool):
        return f"routing {target.key} tool is {tool.work_center if tool else 'missing'}, not {request.tool}"
    return ""


class ChangeRouting(Step):
    """CA02: open the routing, type the After capacity / cavity / ME / MU on the layout rows, save.
    Only when the routing fits its layout and SAP still has the Before values."""
    name, phase = "ChangeRouting", "routing"

    def applies(self, row):
        return row.request.action is Action.CHANGE

    def plan(self, row, ctx):
        request, plan = row.request, row.plan
        params = request.params
        if (params.after_resource, params.after_tool) != (request.resource, request.tool):
            plan.skip[self.name] = "resource / tool change not supported yet (create new + delete old)"
            return
        target, reason = single_routing(row, ctx.routings(request.material))
        if target is None:
            plan.skip[self.name] = reason
            return
        row.key, plan.target = target.key, target
        if target.deleted:
            plan.skip[self.name] = f"routing inactive {target.key}"
            return

        layout = change_layout(request, target)
        plan.layout = layout.id
        misfit = layouts.check_layout_fit(layout, target, what="routing")
        if misfit:                                       # rows would shift: never type into it
            plan.skip[self.name] = misfit[0]
            plan.warnings.append(f"routing {target.key}: {layouts.overview_text(target)}")
            return
        wrong = target_mismatch(layout, request, target)
        if wrong:
            plan.skip[self.name] = wrong
            return
        if layout.slot(Role.TOOL) and not request.tool:
            plan.skip[self.name] = f"missing Tool for layout {layout.id}"
            return
        if any(s.base_qty == CAPACITY_X_CAVITY for s in layout.slots) and not params.after.tool_cavity:
            plan.skip[self.name] = f"missing Tool Cavity for layout {layout.id}"
            return

        before = compared_values(layout, request, params.before)
        after = compared_values(layout, request, params.after)
        if not differences(after, before):              # every After value already is the Before value
            plan.skip[self.name] = "nothing to change (After = Before)"
            return
        current = current_values(ctx.routing_values(request.material).get(target.key, RoutingValues()))
        if not differences(after, current):
            plan.skip[self.name] = f"already changed {target.key}"
            return
        mismatch = differences(before, current)
        if mismatch:
            plan.skip[self.name] = "before " + "; ".join(mismatch)
            return
        if not layout.verified:
            plan.warnings.append(f"layout {layout.id} not verified on SAP yet")

    def run(self, row, ctx):
        request, sap, key = row.request, ctx.sap, row.key
        layout = layouts.LAYOUTS[row.plan.layout]
        note = ca02.open_routing(sap, key, ctx.routings(key.material).group_size(key.group), ctx.plant)
        if not sap.exists(el.OPERATION_TABLE):
            raise SapError(f"Operation overview not shown for {key} ({sap.where()})")

        values = change_values(layout, request, request.params.after)
        for value in values:
            if value.base_quantity is not None:
                operations.set_base_quantity(sap, value.row, value.base_quantity)
        for value in values:
            if value.details:
                operations.set_details(sap, value.row, list(value.details))
        message = ca02.save(sap, f"routing {key}")

        before = request.params.before.capacity
        text = f"{key} capacity {'' if before is None else f'{before:g} -> '}{request.params.after.capacity:g}"
        text += f" ({note})" if note else ""
        return StepResult.done(f"{text}. {message}" if message else text)
