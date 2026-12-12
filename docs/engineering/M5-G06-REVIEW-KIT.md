# M5-G06 — Human review kit (184-episode audit)

Date: 2026-12-12. Status: PARTIAL — packet re-verified
byte-stable, tooling re-verified green; adjudication BLOCKED
on owner reviewer nominations (0/184, no reviewer named).

This kit layers the M5 review scope on top of the frozen M4
handoff. It does not replace it:

- Reviewer handoff + rubric + COI + consent:
  `docs/engineering/M4-G12-REVIEWER-GUIDE.md` (frozen).
- Replication commands: `docs/engineering/M4-G12-REPLICATION.md`.
- Access process + evidence minimization: `docs/AUDIT_ACCESS.md`.
- Packet protocol: `artifacts/audit-full-v1/review/PACKET.md`.

## 1. Packet state re-verified (read-only, 2026-12-12)

- `packet.json`: 184 episodes, blinded, sha256 `fd846db6…`
  (matches the M4 pin and the sha recorded in decisions.json).
- `decisions.json`: 0/184 recorded, reviewer `null`,
  `complete: false` (via `mini_review status`).
- `answer-key.json`: sha256 `edfc55ea…` — hash-verified only;
  never parsed, scored, or unblinded. No tool in this repo
  reads it except the owner-run final scoring step.
- Working tree clean after the check; no adjudications were
  manufactured, completed, or "checked" by machine.

## 2. Tooling re-verified (synthetic fixtures only)

- `tests/test_mini_review.py`, `test_m4g12_adjudication.py`,
  `test_audit_packet.py`, `test_g25_audit.py`,
  `test_g12_codecheck.py`: 65/65 pass on the current tree.
- Real packet only read (`status`); resolution/consensus paths
  exercised on synthetic fixtures, as in M4.

## 3. M5-specific review scope (what changed since M4)

Nominated reviewers should weigh, in addition to the episode
rubric:

1. G01 trust-boundary fixes: codecheck trust scoping
   (`untrusted` default refuses sandbox-less), recovery
   owner+lease + fenced completion, netproxy vetted-resolve.
   Review question: do the 184 frozen episodes exercise these
   paths, or does the packet predate them? (It predates them:
   eval-20261028. Any claim that G01 fixes are "audit-covered"
   would be false — record this gap, do not fill it.)
2. G03 UX/a11y fixes: contrast tokens, aria labels, claim
   buttons, keyboard import. Same predating caveat.
3. G04 recompute: all M4 research numbers reproduced from raw
   runs; task-level shuffle p=0.125 stands (weak evidence, no
   generality claim). The 184 audit is orthogonal to that
   statistic — it adjudicates episode postconditions, not the
   G10 comparison.
4. Standing provisionals reviewers must NOT treat as vetted:
   0/184 agreement (this audit), DOM-spoof blind spot (6/6
   missed, documented), unmediated live drivers, aggregate
   scratch operator-managed.

## 4. Reviewer nomination record (owner fills, in writing)

| # | Reviewer name | Nominated (date) | COI check | Consent | Packet issued (version) | Decisions returned |
|---|---------------|------------------|-----------|---------|-------------------------|--------------------|
| 1 | _(pending)_   | —                | —         | —       | —                       | —                  |
| 2 | _(pending)_   | —                | —         | —       | —                       | —                  |

Rules (from `AUDIT_ACCESS.md`, restated for the checklist):
each reviewer works under their own name; receives ONLY
`reviewer-packet.json` + `PACKET.md` + `evidence-bundle.zip`;
never receives `packet.json` (recorded verdicts),
`answer-key.json`, live access, or credentials.

## 5. Issuance + return checklist (owner runs)

- [ ] Nominate ≥2 reviewers; record names + COI + consent above.
- [ ] Issue blinded packet set; record packet version per reviewer.
- [ ] Reviewers record check-level P1–P3 booleans per episode
      (research review UI or hand-filled decisions file).
- [ ] Validate each return before accepting:
      `mini_review validate <decisions.json> --packet
      artifacts/audit-full-v1/review` (must exit 0).
- [ ] Run `mini_review consensus` on ≥2 returns; adjudicate
      disagreements explicitly with recorded provenance.
- [ ] Owner-run scoring against the answer key ONLY after all
      adjudication is final. Then re-render per-population
      figures and flip the ledger entry.

## 6. What blocks completion

Independent reviewers with owner authorization — same blocker
as M4-G12. Until then the ledger stays PARTIAL and no
agreement rate is claimed.
