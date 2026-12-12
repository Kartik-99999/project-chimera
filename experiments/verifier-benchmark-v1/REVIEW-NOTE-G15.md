# Review note G15-6 — cluster-collapsed significance (additive annotation)

REPORT.md is frozen and byte-identical; this note lives beside
it instead of editing it.

The pooled McNemar p=1.19e-07 (b=24, c=0) is pseudo-replicated:
within-cell trials are identical repeats, not independent draws
(the report already caveats pooling and names the discordant
counts + cluster bootstrap as primary). Collapsing to one
outcome per task: all 4 tasks are unanimous for the verifier,
i.e. a cluster-collapsed sign test gives p=0.125 — not
significant at task granularity.

Do not lean on 1.19e-07. The preregistered primary evidence
remains the discordant counts (b=24/c=0, direction unanimous
4/4) plus the cluster-bootstrapped gap 0.364 [0.333, 0.444].
