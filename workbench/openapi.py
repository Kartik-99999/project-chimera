"""OpenAPI 3.0 specification for the Workbench API (single source).

Served live at ``GET /api/workbench/openapi.json`` and written to
``docs/openapi.json`` by ``chimera openapi --write``; a test pins the
committed file to this generator, so the two cannot drift.
"""

from __future__ import annotations

from typing import Any, Dict

OPENAPI_VERSION = "3.0.3"
API_VERSION = "1.0.0"

ANALYTIC_NAMES = (
    "overview", "matrix", "latency", "failures", "trends",
    "stages", "drivers", "workflows", "verification", "sauce",
    "sauce-stress", "paired", "stage-durations",
    "campaign-trends",
)

_ARTIFACT_KINDS = ("trace", "snapshot", "actions", "receipt",
                   "screenshot", "stages", "steps", "stepshot")


def _err(desc: str = "Error envelope") -> Dict[str, Any]:
    return {"description": desc,
            "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Error"}}}}


def _json(ref: str, desc: str) -> Dict[str, Any]:
    return {"description": desc,
            "content": {"application/json": {
                "schema": {"$ref": f"#/components/schemas/{ref}"}}}}


def _filter_params() -> list:
    names = ("source", "origin", "driver", "scenario_id", "verdict",
             "status", "workflow_id", "trial_kind", "input_id",
             "campaign_id", "created_from", "created_to", "q")
    return [{"name": n, "in": "query", "required": False,
             "schema": {"type": "string"}}
            for n in names]


def spec() -> Dict[str, Any]:
    """Build the full OpenAPI document from the route inventory."""
    return {
        "openapi": OPENAPI_VERSION,
        "info": {
            "title": "Chimera Workbench API",
            "version": API_VERSION,
            "description": (
                "Local loopback-only API (the server binds "
                "127.0.0.1; Host must be 127.0.0.1/localhost and "
                "cross-origin requests are refused with 403). No "
                "credentials: local access IS the credential, so "
                "never expose this port. Request limits: JSON "
                "bodies at most 1 MB (Content-Type must be "
                "application/json), 32 concurrent handlers "
                "(excess waits, then 503), execution submission "
                "bounded by worker slots (503 when full). "
                "Machine-readable errors are always "
                "{\"error\": message}."),
        },
        "servers": [{"url": "http://127.0.0.1:8130/api/workbench"}],
        "paths": _paths(),
        "components": {"schemas": _schemas()},
    }


def _paths() -> Dict[str, Any]:
    get_id = {"name": "id", "in": "path", "required": True,
              "schema": {"type": "string"}}
    paged = [{"name": "page", "in": "query", "required": False,
              "schema": {"type": "integer", "default": 1}},
             {"name": "page_size", "in": "query", "required": False,
              "schema": {"type": "integer", "default": 50}}]
    return {
        "/health": {
            "get": {"summary": "Liveness plus execution count",
                    "responses": {
                        "200": _json("Health", "ok"),
                        "403": _err()}}},
        "/openapi.json": {
            "get": {"summary": "This specification document",
                    "responses": {
                        "200": {"description": "OpenAPI 3.0 JSON"},
                        "403": _err()}}},
        "/workers": {
            "get": {"summary": "Live capacity + per-worker health",
                    "responses": {
                        "200": _json("Workers", "ok"),
                        "403": _err()}}},
        "/alerts": {
            "get": {"summary": "Redacted alert log, newest first",
                    "parameters": [
                        {"name": "page", "in": "query",
                         "required": False,
                         "schema": {"type": "integer"}},
                        {"name": "page_size", "in": "query",
                         "required": False,
                         "schema": {"type": "integer"}}],
                    "responses": {
                        "200": _json("AlertList", "ok"),
                        "400": _err("Bad pagination"),
                        "403": _err()}}},
        "/events/stream": {
            "get": {"summary": "Bounded server-sent event stream",
                    "parameters": [
                        {"name": "exec_id", "in": "query",
                         "required": False,
                         "schema": {"type": "string"}},
                        {"name": "since", "in": "query",
                         "required": False,
                         "schema": {"type": "integer"}},
                        {"name": "limit", "in": "query",
                         "required": False,
                         "schema": {"type": "integer"}},
                        {"name": "timeout_s", "in": "query",
                         "required": False,
                         "schema": {"type": "number"}}],
                    "responses": {
                        "200": {"description": "text/event-stream; "
                                               "closes after limit "
                                               "events or timeout_s"},
                        "400": _err("Bad stream params"),
                        "403": _err()}}},
        "/emergency/stop": {
            "post": {"summary": "Cancel all open runs + freeze "
                                "admission (confirm)",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"type": "object",
                                       "required": ["confirm"],
                                       "properties": {
                                           "confirm": {
                                               "type": "boolean"},
                                           "reason": {
                                               "type": "string"},
                                           "approval": {
                                               "type": "string"}}}}}},
                     "responses": {
                         "200": _json("EmergencyResult", "ok"),
                         "400": _err("Missing confirm"),
                         "403": _err()}}},
        "/emergency/clear": {
            "post": {"summary": "Re-open admission",
                     "responses": {
                         "200": _json("EmergencyClear", "ok"),
                         "403": _err()}}},
        "/workflows": {
            "get": {"summary": "Available workflow definitions",
                    "responses": {
                        "200": _json("WorkflowList", "ok"),
                        "403": _err()}}},
        "/facets": {
            "get": {"summary": "Distinct values per filter column",
                    "responses": {
                        "200": _json("Facets", "ok"),
                        "403": _err()}}},
        "/executions": {
            "get": {"summary": "Paginated, filterable execution index",
                    "parameters": _filter_params() + paged + [
                        {"name": "sort", "in": "query",
                         "required": False,
                         "schema": {"type": "string",
                                   "default": "-created_at"}}],
                    "responses": {
                        "200": _json("ExecutionIndex", "ok"),
                        "400": _err("Bad sort/filter"),
                        "403": _err()}},
            "post": {
                "summary": "Submit a run (bounded admission)",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"$ref":
                                   "#/components/schemas/"
                                   "SubmitRequest"}}}},
                "responses": {
                    "201": _json("IdResult", "admitted"),
                    "400": _err("Validation failure"),
                    "403": _err("Authorization denial"),
                    "503": _err("No free worker slot")}}},
        "/executions/{id}": {
            "get": {"summary": "One execution with checks/actions/"
                               "failure/receipt",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("ExecutionDetail", "ok"),
                        "403": _err(),
                        "404": _err("Unknown execution")}},
            "delete": {
                "summary": "Delete a finished workbench run",
                "parameters": [get_id],
                "responses": {
                    "200": _json("DeleteResult", "deleted"),
                    "403": _err("History rows are immutable"),
                    "404": _err("Unknown execution"),
                    "409": _err("Run still live")}}},
        "/executions/{id}/pause": {
            "post": {"summary": "Hold a studio run at a step "
                                "boundary (bounded)",
                     "parameters": [get_id],
                     "requestBody": {
                         "required": False,
                         "content": {"application/json": {
                             "schema": {"type": "object",
                                       "properties": {
                                           "seconds": {
                                               "type": "number"},
                                           "approval": {
                                               "type": "string"}}}}}},
                     "responses": {
                         "200": _json("PauseResult", "ok"),
                         "400": _err("Non-studio run / bad seconds"),
                         "403": _err(),
                         "404": _err("Unknown execution")}}},
        "/executions/{id}/resume": {
            "post": {"summary": "Resume a paused run",
                     "parameters": [get_id],
                     "responses": {
                         "200": _json("ResumeResult", "ok"),
                         "403": _err(),
                         "404": _err("Unknown execution")}}},
        "/executions/{id}/recover": {
            "post": {
                "summary": "Run one authorized recovery plan "
                           "(retry|compensate|rollback|manual)",
                "parameters": [get_id],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"type": "object",
                                  "required": ["plan"],
                                  "properties": {
                                      "plan": {"$ref":
                                               "#/components/"
                                               "schemas/RecoveryPlan"},
                                      "approval": {
                                          "type": "string"}}}}}},
                "responses": {
                    "200": _json("RecoveryResult", "ok"),
                    "400": _err("Invalid plan / refused"),
                    "403": _err(),
                    "404": _err("Unknown execution")}}},
        "/executions/{id}/recoveries": {
            "get": {
                "summary": "Failure classification, retry budget, "
                           "and recovery attempts",
                "parameters": [get_id],
                "responses": {
                    "200": _json("RecoveryList", "ok"),
                    "404": _err("Unknown execution")}}},
        "/executions/{id}/recovery-binding": {
            "post": {
                "summary": "Exact Guard binding a recovery plan "
                           "must be approved under",
                "parameters": [get_id],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"type": "object",
                                  "required": ["plan"],
                                  "properties": {
                                      "plan": {"$ref":
                                               "#/components/"
                                               "schemas/RecoveryPlan"}}}}}},
                "responses": {
                    "200": _json("RecoveryBinding", "ok"),
                    "400": _err("Invalid plan"),
                    "404": _err("Unknown execution")}}},
        "/executions/{id}/cancel": {
            "post": {"summary": "Request cancellation of a live run",
                     "parameters": [get_id],
                     "requestBody": {
                         "required": False,
                         "content": {"application/json": {
                             "schema": {"$ref":
                                        "#/components/schemas/"
                                        "ApprovalRef"}}}},
                     "responses": {
                         "200": _json("CancelResult", "ok"),
                         "403": _err("Authorization denial"),
                         "404": _err("Unknown execution")}}},
        "/executions/{id}/artifact": {
            "get": {
                "summary": "Download one evidence artifact",
                "parameters": [get_id, {
                    "name": "kind", "in": "query", "required": True,
                    "schema": {"type": "string",
                              "enum": list(_ARTIFACT_KINDS)}}, {
                    "name": "ref", "in": "query", "required": False,
                    "schema": {"type": "string"},
                    "description": "stepshot PNG name (kind="
                                   "stepshot only)"}],
                "responses": {
                    "200": {"description": "Artifact bytes (JSON "
                                           "or PNG by kind)"},
                    "400": _err("Bad kind/ref"),
                    "403": _err(),
                    "404": _err("Unknown execution/artifact")}}},
        "/executions/{id}/events": {
            "get": _timeline_op(
                "Chronicle events, paginated and filterable")},
        "/executions/{id}/timeline": {
            "get": _timeline_op("Alias of events")},
        "/executions/{id}/graph": {
            "get": {"summary": "Evidence graph with failure + "
                               "offline replay status",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("Graph", "ok"),
                        "403": _err(),
                        "404": _err("Unknown execution")}}},
        "/executions/{id}/compare": {
            "get": {"summary": "Before/after check diff vs a base run",
                    "parameters": [get_id, {
                        "name": "base", "in": "query",
                        "required": True,
                        "schema": {"type": "string"}}],
                    "responses": {
                        "200": _json("Compare", "ok"),
                        "400": _err("Missing base"),
                        "403": _err(),
                        "404": _err("Unknown execution")}}},
        "/executions/{id}/export": {
            "get": {"summary": "Offline-verifiable export "
                               "(receipt + inline bundle)",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("Export", "ok"),
                        "403": _err(),
                        "404": _err("Unknown execution")}}},
        "/analytics/{name}": {
            "get": {"summary": "Precomputed aggregate views",
                    "parameters": [{
                        "name": "name", "in": "path",
                        "required": True,
                        "schema": {"type": "string",
                                  "enum": list(ANALYTIC_NAMES)},
                    }] + _filter_params(),
                    "responses": {
                        "200": {"description": "Aggregate payload "
                                               "(shape varies by "
                                               "analytic)"},
                        "400": _err("Bad filter"),
                        "403": _err(),
                        "404": _err("Unknown analytic")}}},
        "/export.csv": {
            "get": {"summary": "Execution index as CSV",
                    "parameters": _filter_params(),
                    "responses": {
                        "200": {"description": "CSV rows"},
                        "403": _err()}}},
        "/approvals": {
            "get": {"summary": "Pending approval requests",
                    "responses": {
                        "200": _json("ApprovalList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Request approval for an action",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"$ref":
                                        "#/components/schemas/"
                                        "ApprovalRequest"}}}},
                     "responses": {
                         "201": _json("IdResult", "requested"),
                         "400": _err("Bad request"),
                         "403": _err("Policy forbids requesting")}}},
        "/approvals/{id}/approve": {
            "post": {
                "summary": "Approve a request (mints a token)",
                "parameters": [get_id],
                "requestBody": {
                    "required": False,
                    "content": {"application/json": {
                        "schema": {"type": "object",
                                  "properties": {"max_uses": {
                                      "type": "integer",
                                      "minimum": 1,
                                      "default": 1}}}}}},
                "responses": {
                    "200": _json("TokenResult", "approved"),
                    "400": _err("Bad request"),
                    "404": _err("Unknown request")}}},
        "/capabilities/revoke": {
            "post": {"summary": "Revoke an approval token",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"type": "object",
                                       "required": ["token"],
                                       "properties": {"token": {
                                           "type": "string"}}}}}},
                     "responses": {
                         "200": _json("RevokeResult", "ok"),
                         "400": _err("Bad request"),
                         "403": _err()}}},
        "/codeclaims": {
            "post": {
                "summary": "Verify a code-claim as a workbench run "
                           "(Guard -> Veritas -> Chronicle -> Proof)",
                "description": "Reviews attest from the server "
                               "owner's codecheck-approvals.json; "
                               "the request cannot supply approvals.",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"$ref":
                                   "#/components/schemas/"
                                   "CodeclaimRequest"}}}},
                "responses": {
                    "201": _json("IdResult", "verified; see the "
                                            "execution record"),
                    "400": _err("Bad claim/repo"),
                    "403": _err("Authorization denial"),
                    "500": _err("Owner approvals unreadable"),
                    "503": _err("Codecheck lanes busy")}}},
        "/import": {
            "post": {"summary": "Import benchmark history files",
                     "responses": {
                         "200": _json("ImportResult", "ok"),
                         "403": _err(),
                         "500": _err("Import failure")}}},
        "/campaigns": {
            "get": {"summary": "List campaigns",
                    "responses": {
                        "200": _json("CampaignList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Create a campaign",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"type": "object"}}}},
                     "responses": {
                         "201": _json("IdResult", "created"),
                         "400": _err("Validation failure"),
                         "403": _err()}}},
        "/campaigns/{id}": {
            "get": {"summary": "One campaign with trial counts",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("Campaign", "ok"),
                        "403": _err(),
                        "404": _err("Unknown campaign")}}},
        "/campaigns/{id}/{action}": {
            "post": {"summary": "Drive a campaign lifecycle action",
                     "parameters": [get_id, {
                         "name": "action", "in": "path",
                         "required": True,
                         "schema": {"type": "string", "enum": [
                             "start", "pause", "resume",
                             "cancel"]}}],
                     "responses": {
                         "200": _json("Campaign", "ok"),
                         "400": _err("Illegal transition"),
                         "403": _err(),
                         "404": _err("Unknown campaign")}}},
        "/lab/claims": {
            "get": {"summary": "List claim-ledger entries",
                    "parameters": [{
                        "name": "status", "in": "query",
                        "required": False,
                        "schema": {"type": "string"}}, {
                        "name": "type", "in": "query",
                        "required": False,
                        "schema": {"type": "string"}}],
                    "responses": {
                        "200": _json("ClaimList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Register a claim (UNVERIFIED)",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"$ref":
                                        "#/components/schemas/"
                                        "ClaimIn"}}}},
                     "responses": {
                         "201": _json("Claim", "created"),
                         "400": _err("Validation failure"),
                         "403": _err()}}},
        "/lab/claims/{id}": {
            "get": {"summary": "One claim with its evidence chain",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("ClaimChain", "ok"),
                        "403": _err(),
                        "404": _err("Unknown claim")}}},
        "/lab/claims/{id}/verify": {
            "post": {"summary": "Run claim checks (downgrades only)",
                     "parameters": [get_id],
                     "responses": {
                         "200": _json("ClaimVerdict", "ok"),
                         "403": _err(),
                         "404": _err("Unknown claim")}}},
        "/sequences": {
            "get": {"summary": "List sequences",
                    "responses": {
                        "200": _json("SequenceList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Create a sequence",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"type": "object"}}}},
                     "responses": {
                         "201": _json("IdResult", "created"),
                         "400": _err("Validation failure"),
                         "403": _err()}}},
        "/sequences/{id}": {
            "get": {"summary": "One sequence with step counts",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("Sequence", "ok"),
                        "403": _err(),
                        "404": _err("Unknown sequence")}}},
        "/sequences/{id}/{action}": {
            "post": {"summary": "Drive a sequence lifecycle action",
                     "parameters": [get_id, {
                         "name": "action", "in": "path",
                         "required": True,
                         "schema": {"type": "string", "enum": [
                             "start", "pause", "resume",
                             "cancel"]}}],
                     "responses": {
                         "200": _json("Sequence", "ok"),
                         "400": _err("Illegal transition"),
                         "403": _err(),
                         "404": _err("Unknown sequence")}}},
        "/studio/meta": {
            "get": {"summary": "Studio step types, environments, "
                               "bounds",
                    "responses": {
                        "200": _json("StudioMeta", "ok"),
                        "403": _err()}}},
        "/studio/workflows": {
            "get": {"summary": "List studio workflows",
                    "responses": {
                        "200": _json("StudioList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Create a studio workflow",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"$ref":
                                        "#/components/schemas/"
                                        "StudioCreate"}}}},
                     "responses": {
                         "201": _json("IdResult", "created"),
                         "400": _err("Validation failure"),
                         "403": _err()}}},
        "/studio/workflows/{id}": {
            "get": {"summary": "One studio workflow (optional "
                               "pinned version)",
                    "parameters": [get_id, {
                        "name": "version", "in": "query",
                        "required": False,
                        "schema": {"type": "integer"}}],
                    "responses": {
                        "200": _json("StudioWorkflow", "ok"),
                        "400": _err("Bad version"),
                        "403": _err(),
                        "404": _err("Unknown workflow")}},
            "post": {"summary": "Save a new validated version",
                     "parameters": [get_id],
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"type": "object",
                                       "required": ["definition"],
                                       "properties": {"definition": {
                                           "type": "object"}}}}}},
                     "responses": {
                         "200": _json("StudioVersion", "saved"),
                         "400": _err("Invalid definition"),
                         "403": _err(),
                         "404": _err("Unknown workflow")}}},
        "/studio/workflows/{id}/clone": {
            "post": {"summary": "Clone a studio workflow",
                     "parameters": [get_id],
                     "responses": {
                         "201": _json("IdResult", "cloned"),
                         "403": _err(),
                         "404": _err("Unknown workflow")}}},
        "/studio/import": {
            "post": {
                "summary": "Import an exported workflow",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"type": "object"}}}},
                "responses": {
                    "201": _json("IdResult", "imported"),
                    "400": _err("Invalid export"),
                    "403": _err()}}},
        "/studio/workflows/{id}/approval-binding": {
            "post": {
                "summary": "Compute the approval binding for a gate",
                "parameters": [get_id],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"type": "object"}}}},
                "responses": {
                    "200": _json("ApprovalBinding", "ok"),
                    "400": _err("Bad gate/variables"),
                    "403": _err(),
                    "404": _err("Unknown workflow")}}},
        "/studio/workflows/{id}/dryrun": {
            "post": {
                "summary": "Dry-run policy inspection (no execution)",
                "parameters": [get_id],
                "requestBody": {
                    "required": False,
                    "content": {"application/json": {
                        "schema": {"type": "object"}}}},
                "responses": {
                    "200": _json("StudioDryrun", "ok"),
                    "403": _err(),
                    "404": _err("Unknown workflow")}}},
        "/studio/workflows/{id}/export": {
            "get": {"summary": "Export a workflow definition",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("StudioExport", "ok"),
                        "400": _err("Invalid definition"),
                        "403": _err(),
                        "404": _err("Unknown workflow")}}},
        "/studio/templates": {
            "get": {"summary": "List starter templates",
                    "responses": {
                        "200": _json("StudioTemplates", "ok"),
                        "403": _err()}}},
        "/studio/templates/{id}": {
            "get": {"summary": "One starter template",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("StudioTemplate", "ok"),
                        "403": _err(),
                        "404": _err("Unknown template")}}},
        "/studio/schedules": {
            "get": {"summary": "List schedules",
                    "responses": {
                        "200": _json("ScheduleList", "ok"),
                        "403": _err()}},
            "post": {"summary": "Create a bounded schedule "
                                "(explicit confirm)",
                     "requestBody": {
                         "required": True,
                         "content": {"application/json": {
                             "schema": {"$ref":
                                        "#/components/schemas/"
                                        "ScheduleCreate"}}}},
                     "responses": {
                         "201": _json("IdResult", "created"),
                         "400": _err("Validation failure"),
                         "403": _err()}}},
        "/studio/schedules/{id}": {
            "get": {"summary": "One schedule",
                    "parameters": [get_id],
                    "responses": {
                        "200": _json("Schedule", "ok"),
                        "403": _err(),
                        "404": _err("Unknown schedule")}}},
        "/studio/schedules/{id}/stop": {
            "post": {"summary": "Stop a schedule",
                     "parameters": [get_id],
                     "responses": {
                         "200": _json("Schedule", "ok"),
                         "403": _err(),
                         "404": _err("Unknown schedule")}}},
        "/studio/validate": {
            "post": {
                "summary": "Validate a definition without saving",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {
                        "schema": {"type": "object"}}}},
                "responses": {
                    "200": _json("StudioErrors", "ok"),
                    "400": _err("Malformed definition"),
                    "403": _err()}}},
    }


def _timeline_op(summary: str) -> Dict[str, Any]:
    return {
        "summary": summary,
        "parameters": [
            {"name": "id", "in": "path", "required": True,
             "schema": {"type": "string"}},
            {"name": "kinds", "in": "query", "required": False,
             "schema": {"type": "string"},
             "description": "Comma-separated event kinds"},
            {"name": "sources", "in": "query", "required": False,
             "schema": {"type": "string"},
             "description": "Comma-separated event sources"},
            {"name": "page", "in": "query", "required": False,
             "schema": {"type": "integer", "default": 1}},
            {"name": "page_size", "in": "query", "required": False,
             "schema": {"type": "integer", "default": 100}}],
        "responses": {
            "200": _json("Timeline", "ok"),
            "400": _err("Bad pagination"),
            "403": _err(),
            "404": _err("Unknown execution")}}


def _schemas() -> Dict[str, Any]:
    event_kinds = ("goal", "policy", "execution", "observation",
                   "condition", "verdict", "receipt", "lifecycle")
    event_sources = ("executor", "worker", "monitor", "judge",
                     "operator", "system")
    return {
        "Error": {
            "type": "object", "required": ["error"],
            "properties": {"error": {"type": "string"}}},
        "Health": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"},
                          "executions": {"type": "integer"}}},
        "WorkflowList": {
            "type": "object",
            "properties": {"workflows": {
                "type": "array", "items": {"type": "object"}}}},
        "Facets": {
            "type": "object",
            "properties": {"facets": {"type": "object"}}},
        "SubmitRequest": {
            "type": "object",
            "required": ["workflow_id", "driver"],
            "properties": {
                "workflow_id": {"type": "string"},
                "driver": {"type": "string"},
                "params": {"type": "object", "default": {}},
                "profile": {"type": "string"},
                "confirm_profile": {
                    "type": "boolean",
                    "description": "Must be boolean true for "
                                   "profile runs"},
                "approval": {
                    "type": "string",
                    "description": "Approval token when policy "
                                   "requires one"}}},
        "IdResult": {
            "type": "object", "required": ["id"],
            "properties": {"id": {"type": "string"}}},
        "DeleteResult": {
            "type": "object",
            "properties": {
                "deleted": {"type": "string"},
                "files_deleted": {"type": "integer"}}},
        "CancelResult": {
            "type": "object",
            "properties": {
                "cancelled": {"type": "boolean"},
                "status": {"type": "string",
                          "description": "Row state right now; a "
                                         "request is not a "
                                         "termination"}}},
        "PauseResult": {
            "type": "object",
            "properties": {
                "paused": {"type": "boolean"},
                "status": {"type": "string"}}},
        "ResumeResult": {
            "type": "object",
            "properties": {
                "resumed": {"type": "boolean"},
                "status": {"type": "string"}}},
        "RecoveryPlan": {
            "type": "object",
            "required": ["strategy", "reason"],
            "properties": {
                "strategy": {"type": "string",
                             "enum": ["retry", "compensate",
                                      "rollback", "manual"]},
                "reason": {"type": "string"},
                "approvals": {"type": "object"}}},
        "RecoveryResult": {
            "type": "object",
            "properties": {
                "duplicate": {"type": "boolean"},
                "attempt_id": {"type": "string"},
                "status": {"type": "string"},
                "detail": {"type": "string"},
                "new_exec_id": {"type": "string"},
                "exec_id": {"type": "string"},
                "key": {"type": "string"}}},
        "RecoveryBinding": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "scope": {"type": "object"},
                "params": {"type": "object"},
                "fingerprint": {"type": "string"}}},
        "RecoveryList": {
            "type": "object",
            "properties": {
                "classification": {"type": "object"},
                "retryable": {"type": "boolean"},
                "retries_used": {"type": "integer"},
                "retry_budget": {"type": "integer"},
                "attempts": {"type": "array",
                             "items": {"type": "object"}}}},
        "ApprovalRef": {
            "type": "object",
            "properties": {"approval": {"type": "string"}}},
        "ExecutionIndex": {
            "type": "object",
            "properties": {
                "rows": {"type": "array",
                         "items": {"type": "object"}},
                "page": {"type": "integer"},
                "page_size": {"type": "integer"},
                "total": {"type": "integer"}}},
        "Check": {
            "type": "object",
            "properties": {
                "check_id": {"type": "string"},
                "satisfied": {"type": "boolean", "nullable": True},
                "detail": {"type": "string"}}},
        "Failure": {
            "type": "object",
            "properties": {
                "stage": {"type": "string"},
                "reason": {"type": "string"},
                "check_id": {"type": "string"},
                "action_seq": {"type": "integer"},
                "action_type": {"type": "string"},
                "error_type": {"type": "string"},
                "undecided": {"type": "array",
                             "items": {"type": "string"}}}},
        "ExecutionDetail": {
            "type": "object",
            "properties": {"execution": {"type": "object"}}},
        "Event": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "seq": {"type": "integer"},
                "kind": {"type": "string",
                        "enum": list(event_kinds)},
                "source": {"type": "string",
                          "enum": list(event_sources)},
                "summary": {"type": "string"},
                "parent_id": {"type": "integer", "nullable": True},
                "redacted": {"type": "boolean"}}},
        "Timeline": {
            "type": "object",
            "properties": {
                "rows": {"type": "array",
                         "items": {"$ref":
                                   "#/components/schemas/Event"}},
                "page": {"type": "integer"},
                "page_size": {"type": "integer"},
                "total": {"type": "integer"}}},
        "Graph": {
            "type": "object",
            "properties": {
                "run": {"type": "string"},
                "nodes": {"type": "array",
                         "items": {"type": "object"}},
                "edges": {"type": "array",
                         "items": {"type": "object"}},
                "failure": {"type": "object", "nullable": True},
                "replay": {"type": "object", "nullable": True},
                "counts": {"type": "object"}}},
        "Compare": {
            "type": "object",
            "properties": {
                "base": {"type": "object"},
                "current": {"type": "object"},
                "checks": {"type": "object"},
                "verdict_changed": {"type": "boolean"}}},
        "Export": {
            "type": "object",
            "properties": {
                "format": {"type": "string"},
                "run_id": {"type": "string"},
                "receipt": {"type": "object", "nullable": True},
                "bundle": {"type": "object", "nullable": True}}},
        "ApprovalList": {
            "type": "object",
            "properties": {"approvals": {
                "type": "array", "items": {"type": "object"}}}},
        "ApprovalRequest": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "scope": {"type": "object"},
                "params": {"type": "object"}}},
        "TokenResult": {
            "type": "object",
            "properties": {"token": {"type": "string"}}},
        "RevokeResult": {
            "type": "object",
            "properties": {"revoked": {"type": "boolean"}}},
        "Workers": {
            "type": "object",
            "properties": {
                "slots_total": {"type": "integer"},
                "slots_held": {"type": "integer"},
                "slots_free": {"type": "integer"},
                "open_executions": {"type": "integer"},
                "inflight_limit": {"type": "integer"},
                "frozen": {"type": "boolean"},
                "abandoned": {"type": "array",
                              "items": {"type": "string"}},
                "workers": {"type": "array",
                           "items": {"type": "object"}}}},
        "AlertList": {
            "type": "object",
            "properties": {
                "rows": {"type": "array",
                        "items": {"type": "object"}},
                "page": {"type": "integer"},
                "page_size": {"type": "integer"},
                "total": {"type": "integer"}}},
        "EmergencyResult": {
            "type": "object",
            "properties": {
                "frozen": {"type": "boolean"},
                "cancelled": {"type": "array",
                             "items": {"type": "string"}},
                "reason": {"type": "string"}}},
        "EmergencyClear": {
            "type": "object",
            "properties": {"cleared": {"type": "boolean"}}},
        "ImportResult": {
            "type": "object",
            "properties": {
                "imported": {"type": "integer"},
                "files": {"type": "array",
                         "items": {"type": "string"}},
                "total": {"type": "integer"}}},
        "CodeclaimRequest": {
            "type": "object",
            "required": ["repo", "claim"],
            "properties": {
                "repo": {"type": "string",
                        "description": "Controlled repository path"},
                "claim": {"type": "object",
                         "description": "Codecheck claim (pinned "
                                        "sha, paths, test, command, "
                                        "optional ci/review)"},
                "approval": {"type": "string",
                             "description": "Approval token when "
                                            "policy requires one"},
                "timeout": {"type": "number", "default": 300.0,
                            "description": "Test budget, 1..3600s"},
                "trust": {"type": "string", "default": "untrusted",
                          "enum": ["untrusted", "local"],
                          "description": "Sandbox-less execution "
                                       "scope: untrusted claims "
                                       "refuse without an OS "
                                       "sandbox; local declares a "
                                       "repo you authored"}}},
        "CampaignList": {
            "type": "object",
            "properties": {"campaigns": {
                "type": "array", "items": {"type": "object"}}}},
        "Campaign": {
            "type": "object",
            "properties": {"campaign": {"type": "object"}}},
        "ClaimList": {
            "type": "object",
            "properties": {"claims": {
                "type": "array", "items": {"type": "object"}}}},
        "Claim": {
            "type": "object",
            "properties": {"claim": {"type": "object"}}},
        "ClaimIn": {
            "type": "object",
            "required": ["id", "text", "type", "source",
                         "support", "method", "artifacts",
                         "provenance", "limitations", "status"],
            "properties": {
                "id": {"type": "string"},
                "text": {"type": "string"},
                "type": {"type": "string"},
                "source": {"type": "string"},
                "support": {"type": "array",
                            "items": {"type": "string"}},
                "method": {"type": "string"},
                "artifacts": {"type": "array",
                              "items": {"type": "string"}},
                "provenance": {"type": "object"},
                "limitations": {"type": "string"},
                "status": {"type": "string"}}},
        "ClaimChain": {
            "type": "object",
            "properties": {
                "claim": {"type": "object"},
                "nodes": {"type": "array",
                          "items": {"type": "object"}},
                "findings": {"type": "array",
                             "items": {"type": "object"}},
                "trail_end": {"type": "string"}}},
        "ClaimVerdict": {
            "type": "object",
            "properties": {
                "claim": {"type": "object"},
                "findings": {"type": "array",
                             "items": {"type": "object"}},
                "demoted_to": {"type": "string",
                               "nullable": True}}},
        "SequenceList": {
            "type": "object",
            "properties": {"sequences": {
                "type": "array", "items": {"type": "object"}}}},
        "Sequence": {
            "type": "object",
            "properties": {"sequence": {"type": "object"}}},
        "StudioMeta": {
            "type": "object",
            "properties": {
                "step_types": {"type": "array",
                              "items": {"type": "string"}},
                "environments": {"type": "array",
                                "items": {"type": "string"}},
                "defaults": {"type": "object"},
                "bounds": {"type": "object"}}},
        "StudioList": {
            "type": "object",
            "properties": {"workflows": {
                "type": "array", "items": {"type": "object"}}}},
        "StudioWorkflow": {
            "type": "object",
            "properties": {"workflow": {"type": "object"}}},
        "StudioVersion": {
            "type": "object",
            "properties": {"id": {"type": "string"},
                          "version": {"type": "integer"}}},
        "StudioCreate": {
            "type": "object", "required": ["name", "environment"],
            "properties": {
                "name": {"type": "string", "maxLength": 120},
                "description": {"type": "string"},
                "environment": {"type": "string",
                               "enum": ["demo", "saucedemo"]},
                "env_params": {"type": "object"}}},
        "StudioErrors": {
            "type": "object",
            "properties": {"errors": {
                "type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "step": {"type": "string"},
                        "code": {"type": "string"},
                        "message": {"type": "string"}}}}}},
        "ApprovalBinding": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "scope": {"type": "object"},
                "params": {"type": "object"}}},
        "StudioDryrun": {
            "type": "object",
            "properties": {
                "errors": {"type": "array",
                          "items": {"type": "object"}},
                "approvals_needed": {"type": "array",
                                    "items": {"type": "object"}},
                "preview": {"type": "array",
                           "items": {"type": "string"}},
                "variables": {"type": "object"}}},
        "StudioExport": {
            "type": "object",
            "properties": {
                "format": {"type": "string"},
                "name": {"type": "string"},
                "environment": {"type": "string"},
                "definition": {"type": "object"}}},
        "StudioTemplates": {
            "type": "object",
            "properties": {"templates": {
                "type": "array", "items": {"type": "object"}}}},
        "StudioTemplate": {
            "type": "object",
            "properties": {"template": {"type": "object"}}},
        "ScheduleList": {
            "type": "object",
            "properties": {"schedules": {
                "type": "array", "items": {"type": "object"}}}},
        "Schedule": {
            "type": "object",
            "properties": {"schedule": {"type": "object"}}},
        "ScheduleCreate": {
            "type": "object",
            "required": ["workflow_id", "confirm",
                         "expires_in_s"],
            "properties": {
                "workflow_id": {"type": "string"},
                "version": {"type": "integer"},
                "variables": {"type": "object"},
                "driver": {"type": "string",
                           "enum": ["chimera", "baseline-a"]},
                "confirm": {"type": "boolean"},
                "max_runs": {"type": "integer",
                             "minimum": 1, "maximum": 100},
                "interval_s": {"type": "number", "minimum": 5.0},
                "first_run_in_s": {"type": "number",
                                   "minimum": 0},
                "expires_in_s": {"type": "number",
                                 "exclusiveMinimum": True,
                                 "minimum": 0,
                                 "maximum": 604800}}},
    }
