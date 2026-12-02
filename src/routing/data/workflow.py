"""OpCenter (SQL Server) workflow queries."""
import pandas as pd

from routing.core.db import mssql_conn

STEP_COLUMNS = [
    "MaterialKey", "WorkflowName", "WorkflowRevision", "ERPRouteRevision", "Status",
    "WorkflowDescription", "StepName", "Xlocation", "Ylocation", "RouteStepId",
    "RouteStepName", "Sequence", "ERPRouteName", "ToSpec", "IsLastStep",
    "WorkflowId", "DuplicateCount",
]


def fetch_workflow_steps(workflow_names):
    """Steps of the current revision of each workflow, in sequence order (one row per step).

    OpCenter can hold several WorkflowBase records with the same name. Only one is kept per name:
    the one whose ERP route name equals the workflow name, then the newest WorkflowId.
    DuplicateCount = number of records found for the name (> 1 means duplicates).
    """
    if not workflow_names:
        return pd.DataFrame(columns=STEP_COLUMNS)

    placeholders = ",".join(["?"] * len(workflow_names))
    query = f"""
WITH wf_pick AS (
    SELECT
        wfb.WorkflowName,
        wf.WorkflowId,
        wf.WorkflowRevision,
        wf.Description,
        erp.ERPRouteRevision,
        erp.Status,
        erb.ERPRouteName,
        COUNT(*) OVER (PARTITION BY wfb.WorkflowName) AS DuplicateCount,
        ROW_NUMBER() OVER (
            PARTITION BY wfb.WorkflowName
            ORDER BY
                CASE WHEN erb.ERPRouteName = wfb.WorkflowName THEN 0 ELSE 1 END,
                wf.WorkflowId DESC
        ) AS rn
    FROM [STDS].[EXCRSCh].Workflow wf
    INNER JOIN [STDS].[EXCRSCh].WorkflowBase wfb WITH (NOLOCK)
        ON wf.WorkflowId = wfb.RevOfRcdId
    LEFT JOIN [STDS].[EXCRSCh].ERPRoute erp WITH (NOLOCK)
        ON erp.ERPRouteId = CASE
            WHEN wf.ERPRouteId = '0000000000000000' THEN (
                SELECT eb.RevOfRcdId
                FROM [STDS].[EXCRSCh].ERPRouteBase eb
                WHERE eb.ERPRouteBaseId = wf.ERPRouteBaseId
            )
            ELSE wf.ERPRouteId
        END
    LEFT JOIN [STDS].[EXCRSCh].ERPRouteBase erb WITH (NOLOCK)
        ON erb.ERPRouteBaseId = erp.ERPRouteBaseId
    WHERE wfb.WorkflowName IN ({placeholders})
)
SELECT
    LEFT(p.WorkflowName, CHARINDEX('-', p.WorkflowName + '-') - 1) AS MaterialKey,
    p.WorkflowName,
    p.WorkflowRevision,
    p.ERPRouteRevision,
    p.Status,
    p.Description AS WorkflowDescription,
    ws.WorkflowStepName AS StepName,
    ws.Xlocation,
    ws.Ylocation,
    ws.RouteStepId,
    rs.Name AS RouteStepName,
    ws.Sequence,
    p.ERPRouteName,
    LEAD(ws.WorkflowStepName) OVER (
        PARTITION BY p.WorkflowId
        ORDER BY ws.Sequence
    ) AS ToSpec,
    ws.IsLastStep,
    p.WorkflowId,
    p.DuplicateCount
FROM wf_pick p
LEFT JOIN [STDS].[EXCRSCh].WorkflowStep ws WITH (NOLOCK)
    ON ws.WorkflowId = p.WorkflowId
LEFT JOIN [STDS].[EXCRSCh].RouteStep rs WITH (NOLOCK)
    ON rs.RouteStepId = ws.RouteStepId
WHERE p.rn = 1
ORDER BY p.WorkflowName, ws.Sequence;
    """

    with mssql_conn() as conn:
        return pd.read_sql(query, conn, params=list(workflow_names))


def fetch_active_erp_route_revisions(route_names):
    """Active ERP route revision (revision of record) per ERP route name: {name: revision}."""
    route_names = list(dict.fromkeys(name for name in route_names if name))
    if not route_names:
        return {}

    placeholders = ",".join(["?"] * len(route_names))
    query = f"""
SELECT
    erb.ERPRouteName,
    erp.ERPRouteRevision
FROM [STDS].[EXCRSCh].ERPRouteBase erb WITH (NOLOCK)
INNER JOIN [STDS].[EXCRSCh].ERPRoute erp WITH (NOLOCK)
    ON erp.ERPRouteId = erb.RevOfRcdId
WHERE erb.ERPRouteName IN ({placeholders});
    """

    with mssql_conn() as conn:
        revision_df = pd.read_sql(query, conn, params=route_names)

    return dict(zip(revision_df["ERPRouteName"].str.strip(), revision_df["ERPRouteRevision"].str.strip()))
