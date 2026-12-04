# Superseded run — construction flaw, kept for the record

This run's F1 condition used the product title "Kite A" (6 normalized
chars). The flipkart judge's `_same_product` requires a ≥12-char
overlap as a deliberate anti-false-match guard, so F1 judged F2=F —
a fixture-construction flaw, not a judge bug (real listing titles
are far longer). H1 read 7/8 on this run.

Fix: F-conditions rebuilt with a realistic title
("Kite A Pro High-Flyer 256GB"); see manifest.json. Re-ran as
`runs/20261204T160143Z/` (14/14 match). This directory is preserved
unchanged so the mistake stays inspectable.

Honest corollary recorded in REPORT.md limits: products whose
normalized titles are under 12 chars can never verify under the
current judge — a known judge limitation, not changed by this
experiment.
