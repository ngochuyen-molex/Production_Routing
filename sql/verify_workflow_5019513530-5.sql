-- Verify fetch_workflow_steps for workflow 5019513530-5 (OpCenter SQL Server).
-- 3 WorkflowBase rows share this name, each pointing to its own Workflow record.
-- Run query 1 (current) and query 2 (fixed) and compare.


-- ============================================================
-- 0. DIAGNOSTIC: all Workflow records behind the name
-- ============================================================
-- Expected: 3 rows (...41185 / ...41186 -> ERP route 5019513530-4, ...41187 -> 5019513530-5)

SELECT
    wfb.WorkflowBaseId,
    wfb.WorkflowName,
    wf.WorkflowId,
    wf.WorkflowRevision,
    wf.Description,
    erb.ERPRouteName,
    erp.ERPRouteRevision,
    (SELECT COUNT(*) FROM [STDS].[EXCRSCh].WorkflowStep ws WHERE ws.WorkflowId = wf.WorkflowId) AS StepCount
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
WHERE wfb.WorkflowName = '5019513530-5'
ORDER BY wf.WorkflowId;


-- ============================================================
-- 1. CURRENT QUERY (src/routing/data/workflow.py)
-- ============================================================
-- Expected (bug): 21 rows, mixed ERP routes, ToSpec chained across the 3 workflows

SELECT
    LEFT(wfb.WorkflowName, CHARINDEX('-', wfb.WorkflowName + '-') - 1) AS MaterialKey,
    wfb.WorkflowName,
    wf.WorkflowId,  -- added for verification only
    wf.WorkflowRevision,
    erp.ERPRouteRevision,
    erp.Status,
    wf.Description AS WorkflowDescription,
    ws.WorkflowStepName AS StepName,
    ws.Xlocation,
    ws.Ylocation,
    ws.RouteStepId,
    rs.Name AS RouteStepName,
    ws.Sequence,
    erb.ERPRouteName,
    LEAD(ws.WorkflowStepName) OVER (
        PARTITION BY wfb.WorkflowName
        ORDER BY ws.Sequence
    ) AS ToSpec,
    ws.IsLastStep
FROM [STDS].[EXCRSCh].Workflow wf
INNER JOIN [STDS].[EXCRSCh].WorkflowBase wfb WITH (NOLOCK)
    ON wf.WorkflowId = wfb.RevOfRcdId
LEFT JOIN [STDS].[EXCRSCh].WorkflowStep ws WITH (NOLOCK)
    ON ws.WorkflowId = wf.WorkflowId
LEFT JOIN [STDS].[EXCRSCh].RouteStep rs WITH (NOLOCK)
    ON rs.RouteStepId = ws.RouteStepId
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
WHERE wfb.WorkflowName IN ('5019513530-5')
ORDER BY wfb.WorkflowName, ws.Sequence;


-- ============================================================
-- 2. FIXED QUERY
-- ============================================================
-- One Workflow record per name: ERP route name = workflow name first, then newest WorkflowId.
-- LEAD partitioned by WorkflowId. DuplicateCount > 1 -> warning in Issues sheet.
-- Expected: 7 rows, WorkflowId ...41187, ERP route 5019513530-5 (A), DuplicateCount = 3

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
    WHERE wfb.WorkflowName IN ('5019513530-5')
)
SELECT
    LEFT(p.WorkflowName, CHARINDEX('-', p.WorkflowName + '-') - 1) AS MaterialKey,
    p.WorkflowName,
    p.WorkflowId,  -- added for verification only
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
    p.DuplicateCount
FROM wf_pick p
LEFT JOIN [STDS].[EXCRSCh].WorkflowStep ws WITH (NOLOCK)
    ON ws.WorkflowId = p.WorkflowId
LEFT JOIN [STDS].[EXCRSCh].RouteStep rs WITH (NOLOCK)
    ON rs.RouteStepId = ws.RouteStepId
WHERE p.rn = 1
ORDER BY p.WorkflowName, ws.Sequence;
