# M5 skills, agents, and reviews actually used

Mission 5 §2 requires discovery of real specialized subagents
and skills before implementation, with source, immutable
revision, license, files inspected, real commands/results, and
disposition. No delegation is claimed below that did not
happen. A machine subagent is never presented as an
independent human reviewer.

## Environment capabilities (verified 2026-12-12, this session)

- Subagents: only `general-purpose` and `workflow-subagent`
  agent definitions exist in this environment (session agent
  catalog, same as M4). No dedicated security, Python,
  Playwright, cryptography, statistics, a11y, or QA agent
  definitions are installed. Bounded specialist tasks go to
  general-purpose subagents with exact revision, permitted
  tools, acceptance checks, and expected artifacts; each is
  logged below with real commands and results.
- MCP servers: none available in this session (no MCP tool
  family in the session tool list). MCP review is by reading
  the committed `mcp/` implementation plus fixture-server
  negative tests, not via a live MCP host.
- Browser control: no hosted browser tool; local
  Playwright/Chromium driven through executed test code.
- Network: read-only GitHub API + `gh` CLI verified working
  (remote SHA, CI runs/logs, PR/release lists retrieved
  2026-12-12 for M5-G00).

## Installed skills applicable to M5 (harness catalog, this session)

| Skill | Applies to | Use |
|---|---|---|
| `security-hardening` | G01/G08 | OWASP-mapped adversarial passes |
| `browser-automation` | G01/G02/G04 | Controlled Playwright probes/tests |
| `skill-scanner` | §2 fallback only | Scan before trusting any external skill |
| `frontend-design-review` / `web-design-guidelines` | G03 | UX/a11y walkthrough criteria |
| `developing-with-streamlit` | none | Not applicable (no Streamlit surface) |
| bundled `git` | all | Commit/push hygiene (no amend/push-force) |
| bundled `python-env` | G02/G07 | Clean-venv install discipline |
| bundled `plan` | planning turns only | Not implementation |

No skill text is reproduced here. Each load is logged below
with the task it served and the artifact it changed.

## External skill inspection (read-only unless stated)

- M4 precedent (2026-12-05): `trailofbits/skills` @
  `149d7b21f4067765b82e67029730b42d228ef4b` inspected
  (CC-BY-SA-4.0); semgrep methodology applied then. M5
  re-verifies prior fixes by executing their tests, not by
  re-claiming them.
- M5 external downloads: none yet. If an installed skill
  proves insufficient, candidates are searched on GitHub,
  pinned, license/dependency/hook-inspected in an isolated
  scratch dir, scanned, and only then applied — every step
  logged here.

## Delegation + skill-load log

| Date | Specialist task | Agent/skill | Revision | Result |
|---|---|---|---|---|
| 2026-12-12 | M5-G00 reconciliation (refs, CI logs, frozen manifest, record reads) | primary agent, no subagent | tree `30db9fb` | All evidence from direct command output; no separate review needed for this docs-only reconciliation (recorded choice, not a waived gate) |
| 2026-12-12 | security-hardening skill: OWASP checklist + trust boundaries for M5-G01 | skill `security-hardening` (user catalog) | SKILL.md verbatim this session | Applied: Steps 1–7 shaped the boundary challenge, entry-point sweep, and M5-SECURITY-FINDINGS.md |
| 2026-12-12 | Adversarial review: G01 trust/lease/DNS diff (read-only) + executed suites | general-purpose subagent `m5g01-trust-review` | uncommitted G01 work @ `d32be0c` base | Verdict SHIP: all 5 fixes held (no bypass/race/contract break); ran 23 + 80 + 31 + 93 + 5 tests + ruff + openapi byte-check, all green. 3 LOW + 3 INFO: 1/2/4 fixed+tested, 3/5 declined with rationale, 6 n/a (ignored build dir). Machine review, not human sign-off |
| 2026-12-12 | Accuracy review: G02 M5-VALIDATION + M5-REVIEW-PACKAGE claims vs tree/remote (read-only) | general-purpose subagent `m5g02-package-review` | uncommitted G02 docs @ `f3636eb` | Verdict FIX (2 one-line nits, both fixed): unqualified verify-frozen.sh path (2 sites) + ungrounded Windows exclusion (grounded in DEPLOYMENT.md). Verified: SHAs/topology, 529-file diff stats, CI 49000167728 1749×3/106, versions ↔ Chromium builds (1223/1259), all §5 paths, M4/M5 finding counts. Vendored the golden driver per its note; re-ran both cells 21/21. Machine review, not human sign-off |
| 2026-12-12 | web-design-guidelines skill: Vercel Web Interface Guidelines fetched live, applied to workbench UI (a11y/focus/forms/contrast) | skill `web-design-guidelines` (user catalog) | https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md @ fetch 2026-12-12 | 5 defects fixed + live-verified (contrast tokens, 2 aria-labels, claim button, import button); probe artifacts distinguished by reading; no separate subagent (each fix verified by execution; recorded choice) |
| 2026-12-12 | M5-G04 independent recompute + replication + BrowserGym feasibility from upstream docs | primary agent, no subagent | raw runs/ + PyPI/GitHub API reads | RECOMPUTE-OK (all numbers + ordering); fresh 42-ep replication 42/42 on current tree; feasibility verdict + blockers, no downloads/stub; no separate subagent (recompute is self-checking by construction; recorded choice) |
| 2026-12-12 | M5-G05 pilot plan: M4 recheck + first-party rate card + BLOCKED audit | primary agent, no subagent | live estimate-only run + dev.meta.ai doc reads | 25/25 green, $1.512/$25 quote live, endpoint/model/rates/limits first-party confirmed, zero calls; no separate subagent (doc-read + single deterministic command; recorded choice) |
| 2026-12-12 | M5-G06 packet re-verify + review kit (read-only) | primary agent, no subagent | mini_review status + sha256 + 65-test run | pins match, 0/184, key never parsed, kit written, PARTIAL recorded; no separate subagent (read-only check + doc; recorded choice) |
| 2026-12-12 | M5-G07 candidate build + supply chain + 3.9 policy | primary agent, no subagent | double build + API tag checks + fresh-venv install/uninstall + doc reconcile | wheel byte-identical (later corrected to content-hash, see G08), sdist content-hash stable, 4/4 pins live-verified, loopback re-verified, RELEASE/README reconciled; no separate subagent (G08 commissions the separate review; recorded choice) |
| 2026-12-12 | M5-G08 final independent challenge (read-only + fresh venvs) | general-purpose subagent `m5g08-final-challenge` | candidate @ `7b313a5` (deltas: test-only `153fd33` + doc-only R1/R2/N1 fixes; no product change — verdict carries, disclosed) | Verdict SHIP, no blockers: all bypass/forgery/refusal probes held (approval replay, cap reuse, param/action swap, unknown action, sandbox-absent both trusts, receipt matrix 6/6, no-quota-claim verified, p=0.125 honestly weak, frozen 3001, packet pins match, install parity incl. Host:evil 403); R1 demo-needs-pytest + R2 wheel-clock-fragile + N1 stale counts each reproduced first-hand and fixed (doc-only); N2 gate TBDs filled at gate. Machine review, not human sign-off |
