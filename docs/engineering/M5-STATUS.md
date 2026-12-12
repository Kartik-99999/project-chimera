# Mission 5 goal ledger (M5-G00–M5-G08)

Branch: `eng/chimera-release-assurance` (PR #3 open, draft).
Base: `origin/main` @ `c6fb4c4` (verified latest remote
2026-12-12; no owner changes). Status values: NOT_STARTED /
IN_PROGRESS / VERIFIED / PARTIAL / BLOCKED. Counts below
reconcile from this ledger only and must total nine goals.

## Ledger

| Goal | Depends | Status | Evidence | Owner gate | Residual risk |
|------|---------|--------|----------|------------|---------------|
| M5-G00 reconcile repo/release state | none | VERIFIED | M5-BASELINE.md (live refs, CI 48991897035 10/10, frozen 3001 green); stale-text follow-up pushed as `9cb6597` (remote verified equal); PR body fixed | none | none new |
| M5-G01 trust boundaries + narrow fixes | G00 | VERIFIED | 5 findings FIXED (F-M5-1–5), 25-test battery + 369 affected green, review SHIP (6 follow-ups dispositioned); `d8089d4` remote-verified | none | see M5-SECURITY-FINDINGS.md residuals |
| M5-G02 review package + clean install | G00, G01 | VERIFIED | wheel + 2 macOS cells + golden 21/21 + CI Linux + local 1744/5; package review FIX nits resolved; `35ccd55` remote-verified | none (human review stays G06 BLOCKED) | rerun on final code rev pending (G07/G08) |
| M5-G03 usability + onboarding | G02 | VERIFIED | 5 a11y fixes live-verified, QS-1/2/3 executed verbatim, narrative + templates in; `5ccca93` remote-verified | none | AT/touch untested (disclosed) |
| M5-G04 research recompute + benchmark feasibility | G00 | VERIFIED | recompute OK, replication 42/42, BrowserGym feasibility done; `c7946d7` remote-verified | new-dep audit + env lock for any adapter build | p=0.125 stands; no new study (judged unjustified) |
| M5-G05 live-model eval | G01, G04 + approval | BLOCKED | M4 prep intact (25/25, $1.512/$25 quote); first-party rate card confirmed; key absent | approval + creds + ceiling + rate-card confirm | zero trials until then |
| M5-G06 human review + 184 audit | G02, G04 + nominations | PARTIAL | packet byte-stable (fd846db6/edfc55ea), tooling 65/65, M5 kit written; review BLOCKED on nominations | reviewer nominations + consent + scope | 0/184 until then |
| M5-G07 release candidate + supply chain | G01–G03 | VERIFIED | candidate `9a7e3ac` CI 10/10 (push + PR-after-rerun); content-hashes recorded; 3.9 retire recommended | Python 3.9 policy; no tag/release/merge at this goal | EOL risk until decided |
| M5-G08 final challenge + release decision | G01–G04, G07 | VERIFIED | separate review SHIP, R1/R2/N1 fixed, decision written; publication BLOCKED (no human review/authorization) | merge/tag/publication authorization | pre-release until human-approved |

Counts: 7 VERIFIED / 0 IN_PROGRESS / 1 PARTIAL / 1 BLOCKED /
0 NOT_STARTED (total 9).

## Footer (updated per goal)

- M5-G00 HEAD: `9cb6597` (remote verified equal; baseline +
  stale-text follow-up; PR body fixed via `gh pr edit`).
  G00-range CI: run 48995206089 10/10 green on `9cb6597`;
  sibling 48995210932 packaging failed on transient pip
  BrokenPipe (infra flake, same-SHA green confirms); both
  `d32be0c` runs green.
- M5-G01 HEAD: `d8089d4` (remote verified equal).
- M5-G02 HEAD: `35ccd55` (remote verified equal).
- M5-G03 HEAD: `5ccca93` (remote verified equal).
- M5-G04 HEAD: `c7946d7` (remote verified equal).
- M5-G05 HEAD: `a1eab27` (remote verified equal; status BLOCKED).
- M5-G06 HEAD: `7e33897` (remote verified equal; status PARTIAL).
- M5-G07/G08 candidate HEAD: `9a7e3ac` (remote verified equal;
  CI 10/10; docs finalize commit on top).
