# M4 skills, agents, and reviews actually used

Mission 4 §2 requires discovery of real specialized subagents and
skills before implementation, with source, immutable revision,
license, files inspected/downloaded, real commands/results, and
disposition. No delegation is claimed below that did not happen.
Builder/reviewer contexts are separated where the harness allows;
at least one reviewer examines the final diff directly.

## Environment capabilities (verified 2026-12-12, this session)

- Subagents: only `general-purpose` and `workflow-subagent` agent
  definitions exist in this environment (verified from the session
  agent catalog). No dedicated Python, Playwright, security,
  cryptography, statistics, or QA agent definitions are installed.
  Bounded specialist tasks are therefore assigned to
  general-purpose subagents with exact revision, permitted tools,
  acceptance checks, and expected artifacts; each is logged below
  with real commands and results. Machine review is not human
  sign-off, and this is marked per review.
- MCP servers: none available in this session (no MCP tool family
  in the session tool list). MCP-protocol review is done by
  reading the committed `mcp/` implementation and the MCP
  2025-06-18 spec text already vendored/referenced in-repo, plus
  fixture-server negative tests — not via a live MCP host.
- Browser control: no hosted browser tool; Playwright/Chromium is
  available locally (see M4-STATUS baseline) and driven through
  real executed test code, not screenshots-by-claim.
- Network: read-only GitHub API + `gh` CLI verified working
  (remote SHA, CI runs, PR/release lists retrieved 2026-12-12).

## Installed skills applicable to M4 (harness catalog, this session)

| Skill | Applies to | Use |
|---|---|---|
| `security-hardening` | G01/G02/G05/G06/G13/G15 | Load before adversarial review passes; OWASP-mapped checks |
| `browser-automation` | G02/G04/G08/G09 | Playwright methodology for controlled browser tests |
| `skill-scanner` | §2 fallback only | Scan before trusting any externally downloaded skill |
| `frontend-design-review` / `web-design-guidelines` | G08/G14 | Command Center a11y/UX pass |
| `developing-with-streamlit` | none | Not applicable (no Streamlit surface) |
| bundled `git` | all | Commit/push hygiene (no amend/push-force) |
| bundled `python-env` | G08/G13 | Clean-venv install discipline |

No skill text is reproduced here. Each load is logged below with
the task it served and the artifact it changed.

## External skill inspection (read-only unless stated)

- Prior mission (2026-12-05) inspected `trailofbits/skills`
  @ `149d7b21f4067765b82e67029730b42d228ef4b` (CC-BY-SA-4.0):
  agentic-actions-auditor NOT APPLICABLE (no AI agents in CI);
  semgrep methodology APPLIED (telemetry off, scoped rulesets,
  full reporting) with a real fix + test. M4 re-verifies that fix
  by executing its test rather than re-claiming it.
- M4 external downloads: none yet. If an installed skill proves
  insufficient, candidates will be searched on GitHub, pinned,
  license/dependency/hook-inspected in an isolated scratch dir,
  scanned, and only then applied — with every step logged here.

## Delegation + skill-load log

| Date | Specialist task | Agent/skill | Revision | Result |
|---|---|---|---|---|
| — | (none yet; G00 performed inline by primary agent) | — | — | — |

## Review disposition

Findings from every review land in `M4-SECURITY-FINDINGS.md`
(G15 consolidates; interim findings accumulate there from G01).
Each row records reviewer identity/type (human vs machine),
scope, verdict, and fix-or-accept disposition with proof tests.
