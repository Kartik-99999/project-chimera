# Changelog

## 0.1.0 — developer preview candidate (unpublished)

Branch `eng/chimera-release-assurance`. No tag, no release, no
deploy without owner approval.

- Local-first supertool: Guard-authorized browser/coding
  execution, deterministic model-free verification (Veritas
  contracts + judges + offline replay), sealed evidence
  bundles, receipts, Chronicle retention, claim ledger.
- Interfaces: `chimera` CLI (14 commands), loopback HTTP API
  + OpenAPI, Python SDK, read-only MCP server over stdio,
  Workbench UI, Research Console.
- Research: preregistered keyless benchmark (H1–H7 pass,
  independent recompute green); verifier-accuracy,
  matched-budget, and arena-pilot reproductions with one
  cosmetic erratum; live-model path prepared but BLOCKED;
  adjudication tooling ready at 0/184.
- Assurance: 1749 pytest (+38 subtests) + 106 Node tests green
  on 3.9/3.11/3.12 (1744 passed + 5 platform-skipped locally);
  ruff/pip-audit/SBOM/gitleaks/research-smoke green; pinned CI
  actions; one scoped 3.9-only waiver.
- Docs: rewritten README, QUICKSTART, CLI/API references,
  threat model, deployment/privacy guide, reviewer guide,
  external replication instructions, this changelog.

Known limits: single-user loopback only (no multi-tenant
SaaS); one benchmarked workflow on local fixtures; Python 3.9
upstream-EOL (3.11+ recommended); no live-model or human
adjudication results yet.
