from pathlib import Path
import pandas as pd
from routing.data.workflow import fetch_active_erp_route_revisions, fetch_workflow_steps as fetch_steps
from routing.opc.tpm_common import clean_string, get_sql_connection, validate_input_columns
from routing.opc.workflow_common import (
    build_source_candidates, fetch_sap_counters, prepare_targets, select_source_workflows, source_not_found_reason,
)


# ============================================================
# CONFIG
# ============================================================

REQUIRED_COLUMNS = ["Material", "group counter", "Resource"]

REVISION_CYCLE = ["A", "B", "C"]
NEW_WORKFLOW_REVISION = "A"
EXISTING_WORKFLOW_STATUS = 2

EXCEL_OUTPUT_COLUMNS = [
    "Execution",
    "Completion Message",
    "Name",
    "Revision",
    "IsRevOfRcd",
    "Description",
    "Notes",
    "Status",
    "ECO",
    "ERP Route",
    "Name",
    "Spec",
    "Sub Workflow",
    "X Location",
    "Y Location",
    "Route Step",
    "to spec",
    "LineType",
    "Is Last Step"
]

LOG_COLUMNS = ["Material", "group counter", "Resource", "Tool", "TargetWorkflowName", "Reason"]


# ============================================================
# PREPARE INPUT
# ============================================================

def build_description(row):
    resource = clean_string(row["Resource"])
    tool = clean_string(row["Tool"])
    material = clean_string(row["Material"])
    if tool in ["0", "0.0"]:
        tool = ""
    return "-".join(part for part in [resource, tool, material] if part)


def prepare_input(input_df):
    # shared: clean Material / group counter, blank rows, TargetWorkflowName
    prepared_df, blank_key_df = prepare_targets(input_df)

    # add-workflow only: Resource / Tool, the new description, conflict check
    prepared_df["Resource"] = prepared_df["Resource"].apply(clean_string)
    prepared_df["Tool"] = prepared_df["Tool"].apply(clean_string) if "Tool" in prepared_df.columns else ""
    prepared_df["NewDescription"] = prepared_df.apply(build_description, axis=1)

    target_summary = (
        prepared_df.groupby("TargetWorkflowName")
        .agg(
            DescriptionCount=("NewDescription", "nunique"),
            ResourceCount=("Resource", "nunique"),
            ToolCount=("Tool", "nunique")
        )
        .reset_index()
    )

    conflict_targets = target_summary[
        (target_summary["DescriptionCount"] > 1)
        | (target_summary["ResourceCount"] > 1)
        | (target_summary["ToolCount"] > 1)
    ]["TargetWorkflowName"]

    conflict_df = prepared_df[prepared_df["TargetWorkflowName"].isin(conflict_targets)].copy()

    prepared_df = (
        prepared_df[~prepared_df["TargetWorkflowName"].isin(conflict_targets)]
        .drop_duplicates(subset=["TargetWorkflowName"], keep="last")
        .copy()
    )

    return prepared_df, blank_key_df, conflict_df


def build_log_row(input_row, reason):
    return {
        "Material": input_row["Material"],
        "group counter": input_row["group counter"],
        "Resource": input_row["Resource"],
        "Tool": input_row["Tool"],
        "TargetWorkflowName": input_row["TargetWorkflowName"],
        "Reason": reason
    }


# ============================================================
# FETCH SAP ROUTING GROUP COUNTERS
# ============================================================

# ============================================================
# FETCH WORKFLOW STEPS BY NAME (CURRENT REVISION)
# ============================================================

def fetch_workflow_steps(workflow_names):
    workflow_names = list(dict.fromkeys(clean_string(name) for name in workflow_names if clean_string(name)))
    if not workflow_names:
        return pd.DataFrame()

    workflow_df = fetch_steps(workflow_names)

    string_columns = [
        "MaterialKey",
        "WorkflowName",
        "WorkflowRevision",
        "ERPRouteRevision",
        "Status",
        "WorkflowDescription",
        "StepName",
        "RouteStepId",
        "RouteStepName",
        "ERPRouteName",
        "ToSpec"
    ]

    for column in string_columns:
        workflow_df[column] = workflow_df[column].apply(clean_string)

    workflow_df["Sequence"] = pd.to_numeric(workflow_df["Sequence"], errors="coerce")

    return workflow_df


# ============================================================
# FETCH ALL STORED REVISIONS OF TARGET WORKFLOWS
# ============================================================

def fetch_workflow_revisions(workflow_names):
    workflow_names = list(dict.fromkeys(clean_string(name) for name in workflow_names if clean_string(name)))
    if not workflow_names:
        return {}

    placeholders = ",".join(["?"] * len(workflow_names))

    query = f"""
    SELECT DISTINCT wfb.WorkflowName, wf.WorkflowRevision
    FROM [STDS].[EXCRSCh].Workflow wf WITH (NOLOCK)
    INNER JOIN [STDS].[EXCRSCh].WorkflowBase wfb WITH (NOLOCK)
        ON wf.WorkflowBaseId = wfb.WorkflowBaseId
    WHERE wfb.WorkflowName IN ({placeholders})
    """

    with get_sql_connection() as conn:
        revision_df = pd.read_sql(query, conn, params=workflow_names)

    revision_df["WorkflowName"] = revision_df["WorkflowName"].apply(clean_string)
    revision_df["WorkflowRevision"] = revision_df["WorkflowRevision"].apply(clean_string).str.upper()

    return revision_df.groupby("WorkflowName")["WorkflowRevision"].apply(set).to_dict()


# ============================================================
# SELECT ONE SOURCE WORKFLOW PER MATERIAL
# ============================================================

# ============================================================
# REVISION RULE
# ============================================================

def next_revision(current_revision, used_revisions):
    current_revision = clean_string(current_revision).upper()
    used_revisions = {clean_string(revision).upper() for revision in used_revisions}

    start = REVISION_CYCLE.index(current_revision) if current_revision in REVISION_CYCLE else -1

    for step in range(1, len(REVISION_CYCLE) + 1):
        candidate = REVISION_CYCLE[(start + step) % len(REVISION_CYCLE)]
        if candidate not in used_revisions:
            return candidate

    return None


# ============================================================
# GENERATE WORKFLOW ROWS
# ============================================================

def build_erp_route(route_name, revision):
    route_name = clean_string(route_name)
    revision = clean_string(revision)
    return f"{route_name} ({revision})" if route_name and revision else route_name


def build_workflow_rows(steps_df, workflow_name, revision, description, status, erp_route_name, erp_revision, source_workflow, block_order):
    new_df = pd.DataFrame(index=steps_df.index)

    # existing revision is updated (status reset), new revision is inserted
    new_df["Execution"] = "UPDATE" if block_order == 0 else "INSERT"
    new_df["Completion Message"] = ""
    new_df["WorkflowName"] = workflow_name
    new_df["Revision"] = revision
    new_df["IsRevOfRcd"] = ""
    new_df["Description"] = description
    new_df["Notes"] = ""
    new_df["Status"] = status
    new_df["ECO"] = ""

    # ERP route revision = active revision (revision of record) of the ERP route, e.g. 5034783809-4 (B)
    new_df["ERP Route"] = build_erp_route(erp_route_name, erp_revision)

    # Second Name and Spec always contain exactly the same value.
    new_df["StepName"] = steps_df["StepName"]
    new_df["Spec"] = new_df["StepName"]

    new_df["Sub Workflow"] = ""
    new_df["X Location"] = steps_df["Xlocation"]
    new_df["Y Location"] = steps_df["Ylocation"]

    new_df["Route Step"] = steps_df["RouteStepName"]
    new_df["to spec"] = steps_df["ToSpec"]

    new_df["LineType"] = ""
    new_df["Is Last Step"] = (new_df["Spec"] == "End Spec").astype(int)

    # These columns are for audit and sorting only.
    new_df["_SourceWorkflow"] = source_workflow
    new_df["_BlockOrder"] = block_order
    new_df["_Sequence"] = steps_df["Sequence"]

    return new_df


def generate_new_workflows(prepared_df, source_df, existing_df, revision_map, active_erp_map):
    generated_frames = []
    missing_source_rows = []
    no_revision_rows = []
    revised_rows = []
    missing_erp_rows = []

    def erp_revision_for(input_row, route_name, fallback_revision):
        # active ERP route revision; workflow revision when the ERP route is not in OpCenter
        active_revision = active_erp_map.get(route_name)
        if active_revision:
            return active_revision
        missing_erp_rows.append(build_log_row(input_row, f"ERP route {route_name} not in OpCenter, used workflow revision {fallback_revision}"))
        return fallback_revision

    for _, input_row in prepared_df.iterrows():
        material = input_row["Material"]
        target_workflow = input_row["TargetWorkflowName"]

        material_source_df = source_df[source_df["Material"] == material] if not source_df.empty else pd.DataFrame()

        if material_source_df.empty:
            missing_source_rows.append(build_log_row(input_row, "No source workflow found for material"))
            continue

        source_workflow = material_source_df["SourceWorkflowName"].iloc[0]
        existing_steps_df = existing_df[existing_df["WorkflowName"] == target_workflow] if not existing_df.empty else pd.DataFrame()

        if existing_steps_df.empty:
            new_revision = NEW_WORKFLOW_REVISION
        else:
            existing_revision = existing_steps_df["WorkflowRevision"].iloc[0]
            new_revision = next_revision(existing_revision, revision_map.get(target_workflow, {existing_revision}))

            if new_revision is None:
                no_revision_rows.append(build_log_row(input_row, f"No free revision ({'/'.join(REVISION_CYCLE)} all used)"))
                continue

            # existing workflow kept as is, only status reset
            existing_route_name = existing_steps_df["ERPRouteName"].iloc[0] or target_workflow
            generated_frames.append(build_workflow_rows(
                existing_steps_df,
                target_workflow,
                existing_revision,
                existing_steps_df["WorkflowDescription"].iloc[0],
                EXISTING_WORKFLOW_STATUS,
                existing_route_name,
                erp_revision_for(input_row, existing_route_name, existing_revision),
                "",
                0
            ))

            revised_rows.append({
                "Material": material,
                "TargetWorkflowName": target_workflow,
                "ExistingRevision": existing_revision,
                "ExistingNewStatus": EXISTING_WORKFLOW_STATUS,
                "NewRevision": new_revision,
                "SourceWorkflowName": source_workflow
            })

        generated_frames.append(build_workflow_rows(
            material_source_df,
            target_workflow,
            new_revision,
            input_row["NewDescription"],
            material_source_df["Status"],
            target_workflow,
            erp_revision_for(input_row, target_workflow, new_revision),
            source_workflow,
            1
        ))

    if generated_frames:
        generated_df = pd.concat(generated_frames, ignore_index=True)
        generated_df = generated_df.sort_values(by=["WorkflowName", "_BlockOrder", "_Sequence"], na_position="last")
    else:
        generated_df = pd.DataFrame()

    return (
        generated_df,
        pd.DataFrame(missing_source_rows, columns=LOG_COLUMNS),
        pd.DataFrame(no_revision_rows, columns=LOG_COLUMNS),
        pd.DataFrame(revised_rows, columns=["Material", "TargetWorkflowName", "ExistingRevision", "ExistingNewStatus", "NewRevision", "SourceWorkflowName"]),
        pd.DataFrame(missing_erp_rows, columns=LOG_COLUMNS).drop_duplicates()
    )


# ============================================================
# BUILD OUTPUT
# ============================================================

def build_upload_output(generated_df):
    if generated_df.empty:
        return pd.DataFrame(columns=EXCEL_OUTPUT_COLUMNS)

    output_df = generated_df[
    [
        "Execution",
        "Completion Message",
        "WorkflowName",
        "Revision",
        "IsRevOfRcd",
        "Description",
        "Notes",
        "Status",
        "ECO",
        "ERP Route",
        "StepName",
        "Spec",
        "Sub Workflow",
        "X Location",
        "Y Location",
        "Route Step",
        "to spec",
        "LineType",
        "Is Last Step"]].copy()

    # Duplicate Name headers are created only at the final Excel export stage.
    output_df.columns = EXCEL_OUTPUT_COLUMNS

    return output_df


def build_generation_audit(generated_df):
    audit_columns = ["TargetWorkflowName", "Revision", "Status", "SourceWorkflowName", "StepCount"]

    if generated_df.empty:
        return pd.DataFrame(columns=audit_columns)

    audit_df = (
        generated_df.assign(Status=generated_df["Status"].astype(str))
        .groupby(["WorkflowName", "Revision", "Status", "_SourceWorkflow", "_BlockOrder"])
        .size()
        .reset_index(name="StepCount")
        .rename(columns={
            "WorkflowName": "TargetWorkflowName",
            "_SourceWorkflow": "SourceWorkflowName"
        })
    )

    return audit_df.sort_values(by=["TargetWorkflowName", "_BlockOrder"])[audit_columns]


def build_duplicate_warnings(prepared_df, steps_df, input_key, steps_key, role):
    # OpCenter has several records with the same workflow name; the query kept only one of them
    if steps_df.empty:
        return pd.DataFrame(columns=LOG_COLUMNS)

    duplicate_df = steps_df[pd.to_numeric(steps_df["DuplicateCount"], errors="coerce") > 1]
    duplicate_df = duplicate_df.drop_duplicates(subset=["WorkflowName"])
    if duplicate_df.empty:
        return pd.DataFrame(columns=LOG_COLUMNS)

    warning_df = prepared_df.merge(
        duplicate_df[list(dict.fromkeys([steps_key, "WorkflowName", "DuplicateCount", "ERPRouteName"]))].drop_duplicates(subset=[steps_key]),
        left_on=input_key,
        right_on=steps_key,
        how="inner",
        suffixes=("", "_steps")
    )
    warning_df["Reason"] = warning_df.apply(
        lambda row: f"{role} {row['WorkflowName']}: {int(row['DuplicateCount'])} OpCenter records, used ERP route {row['ERPRouteName']}",
        axis=1
    )
    return warning_df.reindex(columns=LOG_COLUMNS)


def build_issues(issue_frames):
    issue_columns = LOG_COLUMNS[:-1] + ["Result", "Reason"]
    frames = []

    for issue_df, result, default_reason in issue_frames:
        if issue_df.empty:
            continue

        issue_df = issue_df.reindex(columns=LOG_COLUMNS).copy()
        issue_df["Result"] = result
        if default_reason:
            issue_df["Reason"] = default_reason

        frames.append(issue_df[issue_columns])

    if not frames:
        return pd.DataFrame(columns=issue_columns)

    return pd.concat(frames, ignore_index=True)


# ============================================================
# MAIN
# ============================================================

def main(input_file, output_file):
    input_file = Path(input_file)
    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    print("Reading workflow input file...")

    input_df = pd.read_excel(input_file, dtype=str)
    validate_input_columns(input_df, REQUIRED_COLUMNS)

    prepared_df, blank_key_df, conflict_df = prepare_input(input_df)

    materials = prepared_df["Material"].drop_duplicates().tolist()
    target_workflows = prepared_df["TargetWorkflowName"].drop_duplicates().tolist()

    print(f"Found {len(materials)} material numbers and {len(target_workflows)} target workflows.")
    print("Loading SAP routing group counters...")

    counter_df = fetch_sap_counters(materials)
    candidate_df, target_not_in_sap_df, _ = build_source_candidates(counter_df, prepared_df, LOG_COLUMNS[:-1])

    print(f"Found {len(candidate_df)} candidate source counters. {len(target_not_in_sap_df)} target counters not in SAP.")
    print("Loading one source workflow per material...")

    source_df, selection_df = select_source_workflows(candidate_df, fetch_workflow_steps)
    if not source_df.empty:
        source_df = source_df.merge(selection_df[["Material", "SourceWorkflowName"]], left_on="WorkflowName", right_on="SourceWorkflowName", how="inner")

    source_workflow_count = source_df["SourceWorkflowName"].nunique() if not source_df.empty else 0
    print(f"Found {source_workflow_count} selected source workflows with {len(source_df)} step rows.")

    print("Loading existing target workflows...")

    existing_df = fetch_workflow_steps(target_workflows)
    revision_map = fetch_workflow_revisions(target_workflows)

    existing_count = existing_df["WorkflowName"].nunique() if not existing_df.empty else 0
    print(f"Found {existing_count} existing target workflows.")

    print("Loading active ERP route revisions...")
    existing_route_names = existing_df["ERPRouteName"].tolist() if not existing_df.empty else []
    active_erp_map = fetch_active_erp_route_revisions(target_workflows + existing_route_names)

    generated_df, missing_source_df, no_revision_df, revised_df, missing_erp_df = generate_new_workflows(
        prepared_df,
        source_df,
        existing_df,
        revision_map,
        active_erp_map
    )

    missing_source_df = source_not_found_reason(missing_source_df, candidate_df)

    duplicate_target_df = build_duplicate_warnings(prepared_df, existing_df, "TargetWorkflowName", "WorkflowName", "Target")
    duplicate_source_df = build_duplicate_warnings(prepared_df, source_df, "Material", "Material", "Source")

    issues_df = build_issues([
        (missing_source_df, "Skipped", ""),
        (no_revision_df, "Skipped", ""),
        (conflict_df, "Skipped", "Same target workflow with different Resource/Tool/Description in input"),
        (blank_key_df, "Skipped", "Blank Material or group counter"),
        (target_not_in_sap_df, "Generated with warning", ""),
        (duplicate_target_df, "Generated with warning", ""),
        (duplicate_source_df, "Generated with warning", ""),
        (missing_erp_df, "Generated with warning", "")
    ])

    upload_df = build_upload_output(generated_df)
    generation_audit_df = build_generation_audit(generated_df)

    new_workflow_count = generated_df[generated_df["_BlockOrder"] == 1]["WorkflowName"].nunique() if not generated_df.empty else 0

    print(f"Generated {new_workflow_count} new workflow revisions with {len(upload_df)} workflow-step rows in total.")
    print(f"Existing workflows set to status {EXISTING_WORKFLOW_STATUS}: {len(revised_df)}.")
    print(f"Missing source workflows: {len(missing_source_df)}.")
    print(f"No free revision: {len(no_revision_df)}.")
    print(f"Target counters not in SAP (warning): {len(target_not_in_sap_df)}.")
    print(f"Duplicate OpCenter workflow records (warning): {len(duplicate_target_df) + len(duplicate_source_df)}.")
    print(f"ERP routes not in OpCenter (warning): {len(missing_erp_df)}.")
    print(f"Conflicting target inputs skipped: {len(conflict_df)}.")
    print(f"Blank Material/group counter rows skipped: {len(blank_key_df)}.")

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        upload_df.to_excel(writer, sheet_name="Workflow To Add", index=False)
        generation_audit_df.to_excel(writer, sheet_name="Generation Audit", index=False)
        revised_df.to_excel(writer, sheet_name="Target Revised", index=False)
        selection_df.to_excel(writer, sheet_name="Source Counter Selection", index=False)
        issues_df.to_excel(writer, sheet_name="Issues", index=False)

    print(f"Finished: {output_file}")
