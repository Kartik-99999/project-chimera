"""Sandbox: disposable rehearsal environments (G19).

Two isolation mechanisms, honestly labeled: disposable browser
contexts (fresh storage/profile per rehearsal — NOT a host
sandbox) and hardened container workers where a container runtime
exists (non-root, read-only base, tmpfs scratch, memory/cpu caps,
no network, no host env, no socket). Fixture reset gives every
rehearsal the same deterministic initial state; dry-run inspects
plans without executing, while rehearsal executes and compares
actual outcomes against contract expectations.

A rehearsal never predicts arbitrary production consequences, and
no real authenticated state or production data enters a demo.
Where isolation cannot contain arbitrary code, arbitrary code
stays disabled: container commands come from a reviewed
allowlist, never from claims.
"""

from __future__ import annotations

SANDBOX_VERSION = 1
