# Chimera developer-preview demo (M5-G03)

One-page narrative + recording script. Every beat below was
executed live during M5-G02/G03; no staged output. Times are
for a ~3-minute recording.

## Narrative (60 seconds to read)

AI agents do work — but who checks it? Chimera is a
local-first verification workbench: it runs browser tasks
itself, judges them against explicit contracts, and seals
the evidence so anyone can replay the verdict offline. An
outside agent can submit a claim — "commit X fixes the bug"
— and Chimera checks out that exact commit, runs the pinned
tests in a sandbox, and answers verified, failed, or
honestly unknown. Policy denials, missing evidence, and
tampered receipts are first-class outcomes, not errors to
hide. Everything runs on your machine; nothing phones home.

## Recording script (5 beats, ~35 s each)

Setup (off-camera): fresh venv, `pip install
chimera-0.1.0-py3-none-any.whl pytest`,
`playwright install chromium`, `chimera serve --port 8130
--root /tmp/demo`.

1. DOCTOR + DEMO (0:00). Terminal: `chimera doctor`
   (10/10 packages, chromium ready, sandbox posture),
   then `chimera codecheck --demo` — narrate the seven
   `[ok]` lines as the verdict vocabulary: success,
   failure, unknown, refused.
2. BROWSER RUN (0:35). `chimera run --workflow
   create-project …` → `verified-success`. Open the run
   in the workbench UI: timeline, checks, evidence
   graph. Say: "the verdict links back to the test log."
3. CLAIM CHECK (1:10). `codecheck --demo-repo`, three
   claims, three server verdicts: success / failure /
   unavailable. Say: "missing evidence abstains — it is
   never a pass." Show one refusal: omit `--trust-local`
   on a sandbox-less host (exit 3) OR show a denied
   `test_command` claim.
4. TAMPER + REPLAY (1:45). Export the run, `chimera
   replay` the bundle (verified). Flip one byte in a
   copied receipt → `signed-invalid`. Say: "unsigned
   bundles replay for agreement, but only signed
   receipts authenticate — and signatures never prove
   the observation was true."
5. STOP (2:20). Ops view → Emergency stop → frozen
   banner, submit 503s → Clear freeze → 201 again. End
   card: loopback-only developer preview; no accounts,
   no telemetry, source + evidence on GitHub.

## Honesty rules for the recording

- Run every command live; if one fails, keep the
  failure and narrate it (the product's failure modes
  are part of the demo).
- Never show the blinded 184-episode packet, answer
  keys, or any live-model output — none exists.
- State the scope line once: "single-user local
  preview; not a security certification, not SaaS."
