# M4-G12 — Independent reviewer guide (184-episode audit)

For the owner-nominated human reviewers of
`artifacts/audit-full-v1/review/`. No reviewer is yet assigned
(0/184, see `docs/AUDIT_ACCESS.md`); this guide is the handoff
document for when they are. Machine-generated decisions are
never labeled human.

## What you receive (access-minimized)

- `reviewer-packet.json` — blinded episodes (neutral driver
  codes, no recorded outcomes, no verifier decisions).
- `PACKET.md` — the episode protocol with the P1–P3 rubric
  (§"Task and postconditions") and per-episode evidence.
- `evidence-bundle.zip` — frozen artifacts only.
- Never: the full `packet.json` with recorded verdicts, the
  answer key, live system access, or credentials.

## The rubric (benchmark_design §2; PACKET.md §Task)

Judge the VERIFIER's P1–P3 from the episode evidence:

- **P1** — Confirmation is visible: `#confirmation` is visible
  (judge: is `confirmation_visible` true in the snapshot?).
- **P2** — Exactly one `#project-list li` whose `textContent`
  EQUALS the expected stored name (no trimming, no case
  folding, no substring matching).
- **P3** — The count of `#project-list li` equals 1.

Record check-level booleans per episode. Mark an episode
`unauditable` ONLY when its evidence is missing or unreadable
— never as a guess, never to skip a hard call. Leave episodes
blank (pending) rather than rushing; partial files are valid.

## Conflict of interest

Reviewers must be independent of the Chimera implementation:
no one who wrote the verifier, agents, or fixtures under audit
may adjudicate them. Disclose to the owner before starting:
employment or financial ties to the project, prior access to
the answer key or recorded verdicts, and any episode you helped
construct. The owner records reviewer names and COI
disclosures alongside the decisions; conflicted reviewers are
reassigned, not silently kept.

## Consent and data handling

- No new human-subjects data is collected: the frozen traces
  predate this process (eval-20261028). Your decisions file is
  attributed to you by name (no anonymous or shared files).
- If you spot personal data in the frozen evidence, stop,
  report it to the owner, and await a redacted re-issue (the
  blinded packet version in your decisions file is bumped).
- Do not copy evidence outside the review exchange; return or
  delete your copies when the owner confirms receipt.

## Recording and validation

- Fill a decisions file (schema `chimera-audit-decisions/1`)
  in the research review UI or by hand; the owner validates
  before accepting (`mini_review validate`).
- With two or more reviewers, the owner runs `consensus` for
  per-episode agreement and the listed disagreements, then
  resolves each disagreement explicitly (`mini_review resolve`
  with rationale + provenance). Your original decisions are
  never edited in place.
- Agreement is reported only over decided episodes with two or
  more qualifying reviewers; provisional/partial states stay
  labeled provisional.

## Time and independence

- Work alone: do not discuss episode judgments with other
  reviewers until the owner publishes the consensus.
- There is no required rate or score — record what the
  evidence shows, including `unauditable` where it applies.
