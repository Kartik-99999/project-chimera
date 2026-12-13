# Security policy

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability.
Email the repository owner via the address on the [owner
profile](https://github.com/Kartik-99999) with:

- what is affected (command, endpoint, file, version/commit);
- steps to reproduce (redact any secrets — use placeholders);
- the impact you see (what an attacker gains, and from where).

Expect an acknowledgement within 7 days. Until a fix ships,
please do not disclose the details publicly. Safe-harbor: good
-faith research against your own local copy is welcome; do not
touch other people's machines, live third-party sites beyond
their terms, or any hosted service in the process.

## Scope

In scope: the Chimera tool itself (CLI, server, SDK, MCP
server, verifier, Guard) as run locally per this repo's docs.
Out of scope: the demo video host, third-party sites the
workflows visit, and any deployment you build yourself (see
`docs/DEPLOYMENT.md` — public SaaS is explicitly unsupported).

## Supported versions

Developer preview `0.1.0` (unpublished candidate) on Python
3.9–3.12 receives best-effort fixes on the mission branch
until the owner cuts a release. No older release exists.
Python 3.9 is upstream-EOL: interpreter bugs there cannot be
fixed by this project (see `docs/engineering/M4-G13-SUPPLY-CHAIN.md`).
