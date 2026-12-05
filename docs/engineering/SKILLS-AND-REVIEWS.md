# Skills, agents, and reviews actually used

Supertool mission §2 requires a record of every specialized agent or
external skill used — or an honest statement that none applied. No
delegation is claimed below that did not happen.

## Environment capabilities (verified 2026-12-05)

- Subagents: only general-purpose workflow agents exist in this
  environment. No dedicated Python, Playwright, security,
  statistics, or QA agent definitions are installed.
- MCP servers: none available in this session.
- Packaged skills: harness catalog skills only (gstack workflow
  helpers, frontend design, trader, etc.); none are security or
  verification specialties applicable to G01–G06.

## External skill inspection (read-only, no installers run)

### trailofbits/skills — agentic-actions-auditor (INSPECTED, NOT USED)

- Repository: https://github.com/trailofbits/skills
- Pinned revision inspected: `149d7b21f4067765b82e67029730b42d228ef4b`
  (main HEAD at inspection time, 2026-12-05)
- License: CC-BY-SA-4.0
- Files read: `plugins/agentic-actions-auditor/skills/
  agentic-actions-auditor/SKILL.md` (methodology text only, via
  read-only GitHub API; nothing downloaded or executed)
- Verdict: NOT APPLICABLE. The skill audits GitHub Actions
  workflows that invoke AI coding agents, and its own "When NOT to
  Use" section excludes repositories whose workflows do not. This
  repo's CI invokes no AI agents. No code, text, or vendored
  component was taken from it.

### trailofbits/skills — semgrep static-analysis skill (APPLIED)

- Same repository, revision, and license as above.
- Files read: `plugins/static-analysis/skills/semgrep/SKILL.md`
  (methodology text only, via read-only GitHub API).
- What was applied: the skill's operating principles — telemetry
  off (`--metrics=off` on every invocation), explicit scoped
  rulesets (`p/python`, `p/security-audit`), product-code scope,
  and full reporting of findings including dismissed ones.
- Execution (2026-12-05, semgrep OSS 1.188.0 installed in a scratch
  venv — no Pro license, so no cross-file taint analysis):
  `semgrep --metrics=off --config p/python --config
  p/security-audit --include='*.py' --exclude='tests/*' chimera
  workbench benchmarks adapters` → 200 rules on 44 files,
  3 findings, 0 errors.
- Triage: two `insecure-file-permissions` hits on intentional
  `0o700` owner-only directories (false positives, dismissed with
  reason); one `dynamic-urllib-use-detected` in
  `chimera/llm.py:307` (true observation — operator-configured URL
  reaches urllib). The URL is operator configuration, never model
  output, but the finding was fixed in code anyway:
  `_check_transport_url` now enforces HTTPS except loopback HTTP,
  with 13 positive/negative cases in
  `test_transport_refuses_non_https_except_loopback`.
- Nothing was downloaded from the skill repo into this project;
  the vendored artifact is the applied methodology plus the fix
  and test above. No skill text is reproduced here beyond short
  factual references (CC-BY-SA attribution: methodology by Trail
  of Bits, https://github.com/trailofbits/skills).

## Delegation log

- No subagent delegation has occurred yet in the supertool mission.
  Prior-mission independent reviews (two subagent rounds on the
  merged branch) are recorded in HANDOVER.md, not here.
