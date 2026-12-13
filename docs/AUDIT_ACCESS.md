# Human audit access process (G25)

## Current state (re-verified 2026-12-12, M4-G12)

- Packet `artifacts/audit-full-v1/review/packet.json`: 184
  episodes, blinded (neutral driver codes), byte-stable
  (sha256 `fd846db6…`, matches the sha recorded in
  decisions.json; working tree clean).
- Decisions `artifacts/audit-full-v1/review/decisions.json`:
  **0/184 recorded, no reviewer named.** Status: provisional.
- Answer key preserved (sha256 `edfc55ea…`, hash-verified
  only — never parsed, scored, or unblinded).
- Disagreement resolution tooling added: `mini_review resolve`
  validates/merges owner resolutions append-only
  (see `docs/engineering/M4-G12-REVIEWER-GUIDE.md` for the
  reviewer handoff and the COI/rubric policy).
- The answer key (`answer-key.json`) exists for scoring AFTER
  human review. It must never be used to synthesize, complete, or
  "check" adjudications, and no tool in this repository reads it
  except the final scoring step run by the owner.

Check live state any time (read-only):

```sh
python3 -m tools.mini_review status \
  --packet artifacts/audit-full-v1/review
python3 -m tools.mini_review consensus <decisions-a.json> <decisions-b.json> \
  --packet artifacts/audit-full-v1/review
```

## Becoming a reviewer (owner action required)

1. The owner nominates reviewers and records their names; each
   reviewer works under their own name (no anonymous or shared
   decisions files).
2. Each reviewer gets: `reviewer-packet.json` (blinded, no answer
   key), `PACKET.md` (protocol), and `evidence-bundle.zip`
   (frozen artifacts only). The full `packet.json` (with recorded
   verdicts) and `answer-key.json` stay with the owner.
3. Reviewers record check-level P1–P3 booleans per episode in the
   research review UI or by hand-filling a decisions file, then
   return it. Validate before accepting:

```sh
python3 -m tools.mini_review validate <decisions.json> \
  --packet artifacts/audit-full-v1/review
```

4. With two or more reviewers, the owner runs `consensus` to see
   per-episode agreement and the listed disagreements, then
   adjudicates disagreements explicitly (adjudication provenance
   recorded alongside the decisions, not silently merged).

## Evidence minimization

- Reviewers receive frozen evidence artifacts only — no live
  system access, no credentials, no personal data beyond what the
  frozen traces contain.
- Consent: frozen traces predate this process (eval-20261028);
  no new human-subjects data is collected. If a reviewer spots
  personal data in the frozen evidence, they report it to the
  owner, who redacts and re-issues the packet (bumping the
  blinded packet version recorded in decisions files).
- Machine-generated decisions are never labeled human. Empty or
  partial decisions files stay `complete: false` in status
  output; provisional rates are reported as provisional.

## What blocks completion

Independent reviewers with owner authorization. Until then the
ledger entry stays PARTIAL (tooling verified, adjudication
pending) and no agreement rate is claimed.
