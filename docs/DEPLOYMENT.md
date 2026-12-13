# Deployment, retention, and privacy (G27)

Local single-user deployment is the default and the only
supported topology. Multi-user authentication, tenant isolation,
and public SaaS are explicitly NOT implemented (see
"Unsupported" below).

## Local deployment

```sh
python3 -m chimera serve --port 8130
```

- The server binds **127.0.0.1 only** (hardcoded in
  `create_server`; no flag changes it) and rejects non-loopback
  `Host` headers plus cross-origin requests (403). There is no
  supported way to expose the execution API publicly: do not put
  the Workbench behind a reverse proxy without adding real
  authentication in front, which Chimera does not provide.
- Health: `GET /api/workbench/health` returns `{"ok": true}`.
- Environment: Chimera needs **no environment variables, no
  credentials, and no network access** to run locally. There is
  no `.env` template because there is nothing to configure;
  optional telemetry writes a local JSONL file only when its
  variable is set, and never transmits.
- Resource limits (enforced, not advisory): 2 browser workers, 32
  HTTP handler slots (excess gets explicit 503), 25 MB artifacts
  per run, 1 MB JSON bodies, per-tool timeouts, alert-log pruning
  past 1000 rows.

## Backup and restore (drill-tested)

The state root holds `data/workbench.db` (SQLite, WAL mode) plus
the artifact tree beside it.

```sh
# Backup (online, transactionally consistent, WAL-safe):
python3 -c "
from workbench.store import Store
Store('data/workbench.db').backup_to('/backup/wb-YYYYMMDD.db')"
# plus: cp -r <state-root>/data <backup>/data

# Restore into a disposable directory and serve it:
cp /backup/wb-YYYYMMDD.db /tmp/restore/data/workbench.db
cp -r /backup/data-traces /tmp/restore/data/
python3 -m chimera serve --root /tmp/restore --port 8131
```

The disposable recovery drill is automated in
`tests/test_g27_ops.py::test_backup_restore_drill_serves_data`:
seed, back up mid-life, restore to a fresh directory, and read
the data back through a new Store. WAL sidecars need no special
handling: the backup API folds them into the snapshot.

## Retention policy

`workbench/retention.py` (CLI: dry-run by default) deletes
terminal runs older than `--keep-days` (positive integer,
required) plus their artifact files **only when contained in the
state root**. It never touches live runs (queued/running/paused),
never touches frozen research (`artifacts/`, `experiments/` —
outside any state root by construction), and never touches the
audit packet or consent-sensitive records. Deletion needs an
explicit non-dry-run invocation (the owner's confirmation); there
is no automatic janitor.

## Privacy: what leaves the machine

Nothing automatically:

| Channel | Default | When it leaves |
|---|---|---|
| Telemetry | off (unset = zero I/O) | only to a local file you name; never transmitted |
| Receipts/exports | on demand | only when you download or copy them |
| Model providers | fake/demo | only if you configure a real endpoint (none configured; G23 BLOCKED) |
| CI | n/a locally | test logs stay in the runner; no secret/artifact upload steps exist |

Stored secrets policy: secret studio variables are redacted at
submit time (`***` on disk; retry refuses redacted replays);
operator approval tokens are never logged or persisted; event
summaries carry types/counts/ids, never values (pinned by
`test_secrets_never_persisted` and the redaction tests).

## Unsupported (explicit)

Public/multi-tenant execution service, billing, marketplace,
plugin autoload, desktop packaging, and production hardening
beyond loopback operation are later-stage options, not present
here. Windows is unsupported (never exercised; no support
claimed). No deployment to owner infrastructure happens without
explicit approval; this document describes local operation only.
