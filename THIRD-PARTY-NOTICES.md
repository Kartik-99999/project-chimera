# Third-party notices

Chimera itself is MIT-licensed (see `LICENSE`). All shipped Chimera
code is standard-library-only at import time; the runtime needs one
third-party package (Playwright, for driving real browsers) and the
dev tooling needs three more. Licenses below were read from each
distribution's own installed METADATA on 2026-12-05; pins live in
`constraints-ci.txt` / `requirements-dev.txt`.

| Distribution | Role | Verified version | License (source) |
|---|---|---|---|
| `playwright` | runtime: real-browser driver (lazy import) | 1.60.0 / 1.65.3 | Apache-2.0 (`License-Expression` in METADATA) |
| `pytest` | dev: test runner | 8.4.2 / 9.2.0 | MIT (`License` in METADATA) |
| `ruff` | dev: lint gate (`ruff check`) | 0.8.6 | MIT (`License-Expression` in METADATA) |
| `pip-audit` | dev: dependency audit | 2.9.0 / 2.10.1 | Apache-2.0 (`License :: OSI Approved :: Apache Software License` classifier + bundled `LICENSE`) |

Transitive dependencies (e.g. what `pytest` or `pip-audit` pull in)
are resolved from PyPI at install time; their licenses ship in their
own METADATA and the set is vulnerability-scanned by `pip-audit` in
CI. No third-party code is vendored into this repository.

Browser binaries (`playwright install chromium`) are downloaded from
the Playwright CDN at setup time and are governed by their own
licenses (Chromium: BSD-style); they are never bundled in the wheel.
