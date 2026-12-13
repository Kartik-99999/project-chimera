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

## Browser network boundary (`benchmarks/netguard.py` + `netproxy.py`)

Playwright routing cannot see redirect-followed hops or WebSocket
handshakes in this stack (proven by probe 2026-12-12). Two layers
close the gap:

- File-policy episodes: routing is airtight (file URLs never
  redirect; the first hop is in-task or aborted).
- Owned origin-policy episodes: ALL context traffic runs through
  the filtering loopback proxy — every redirect hop re-arrives
  for a decision, CONNECT host:ports are allowlisted before any
  tunnel opens, and allowlisted DNS names resolving to
  non-public IPs are refused (rebinding guard). Finished-response
  audit + in-page constructor-shield verification add detection.
  Proven by `tests/test_g02_netclosure.py`: the forbidden server
  sees zero hits/bytes while listed tasks load.

Boundaries (honest): no MITM (CONNECT is origin-level only);
factory-provided contexts on origin URLs are REFUSED outright
(unsupported: no retrofitted proxy possible); the 14 live-site
`chimera/agent.py` drivers navigate without mediation
(page-script exfil residual — see M4-SECURITY-FINDINGS F-NET-3);
the proxy binds loopback only and dies with the episode. DNS
decide-vs-connect race is a documented residual (see netproxy).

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

## Isolated subprocesses (`tools/sandbox.py:run_isolated`)

Every untrusted test/shell run gets: its own process group
(SIGKILLed whole after pass/fail/timeout), a scrubbed
environment (no creds/home/proxy), the OS network sandbox where
one probes alive (negative control: a sandboxed child MUST fail
a loopback connect), per-process ceilings (CPU = wall+60 floor
120 s, 512 MB file writes, live-count+64 processes, 2 GB
address space on Linux; macOS AS recorded unsupported), core
dumps off (disk safety over crash forensics), concurrent pipe
draining into bounded buffers (chatty children truncate, never
wedge; undecodable bytes surface as escapes), and a 1 MB capped
log. The record carries the sandbox label + applied limits —
never a silent unsandboxed run presented as contained. File
ceilings are per-file (aggregate scratch unbounded); fork+rlimit
pre-exec in a threaded server is bounded-loud on failure
(wall timeout + SIGKILL), never silent.

Noncooperative executor workers (M4-G03): the watchdog ladder
settles the row, kills the browser tree, and — when the thread
itself will not unwind — reclaims the RUN SLOT exactly once
while fencing late writes (CAS row + abandoned set +
conditional child writes). The lingering thread is observable
via `workers()["abandoned"]`; subsequent jobs run.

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
