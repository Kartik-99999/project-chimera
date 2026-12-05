# Isolation strength and platform limits

Chimera rehearses in two disposable environments. Neither is
magic; this file states exactly what each contains, what it
does not, and where each runs.

## Browser contexts (`sandbox/contexts.py`)

Each rehearsal gets a fresh incognito Chromium context: empty
cookies/storage, deterministic viewport/locale/timezone, no
shared state with other contexts or runs. Proven by
`test_contexts_isolated_and_resettable`.

- Contains: web storage, cookies, permissions, page JS state.
- Does NOT contain: the host. Page JavaScript cannot escape the
  browser sandbox, but the *driver* (our Python) runs unsandboxed
  by design — a hostile *definition* cannot inject code (all
  fields are data; selectors/URLs are validated), while a hostile
  *page* is outside our threat model (demo fixtures only).
- A browser context is not a general host sandbox. Never claim
  otherwise.

## Container workers (`sandbox/workers.py`, where supported)

`docker run` with: explicit non-root user, read-only base
filesystem, one 64 MB tmpfs scratch dir, 64 MB RAM + 0.5 CPU
caps, `--network none`, a minimal fixed environment (no host
passthrough), no socket mount, fixture input via a read-only
bind. Proven by `verify_isolation` (write/root/net/env/memory
probes must all fail closed) and `test_container_*`.

- Contains: filesystem writes, processes, network, identity,
  memory/CPU within caps, environment.
- Does NOT contain: kernel exploits, side channels, or anything
  outside the container threat model. The daemon itself is
  trusted (standard Docker assumption).
- Commands come from a reviewed allowlist; arbitrary execution
  stays disabled even though the container could hold it.

## Platform matrix

| Host | Browser contexts | Containers | Notes |
|---|---|---|---|
| macOS (dev) | yes | yes, Docker Desktop/VM | No user namespaces; macOS `sandbox-exec` still wraps local test execution (see threat model §9) |
| Linux CI (ubuntu-24.04) | yes | yes, Docker present | Unprivileged userns restricted by the distro; container isolation does not depend on it |
| Neither present | yes | labeled `SandboxUnavailable` skip | Browser rehearsal always works; container tests skip loudly, never fake a pass |

## Residue

- Browser: zero (context + browser closed; disconnection proven
  per rehearsal).
- Containers: `--rm` plus named `rm -f` in `finally`; the only
  residue is the shared, version-pinned image cache, by design.

## Non-promises

- A synthetic rehearsal does not predict arbitrary production
  consequences. It proves the workflow behaves on fixtures.
- No real authenticated browser state or production data enters
  a demo without owner authorization and sanitization. The
  rehearsal API has no parameter that could carry them.
