# Modernization verification

## 2026-12-11: Upstream issues #1, #2, #5 and PRs #3, #4

The evidence is mocked and local, plus one bounded, read-only live check
summarized below.

- **#5 (oldest snapshot `0` on 27.0.0-RC.1).** Already fixed on this branch
  (`extra.properties`, and `_parse_ts` reads `parsed`/`rawvalue`). A
  regression test now uses the exact RC.1 `properties.creation` object from
  the issue.
- **#2 (replication last-run missing after a reboot).** Already fixed on this
  branch (`state` is selected). A regression test covers `job: null` with a
  `state.datetime` `$date`.
- **#1 (EACCES every poll with a read-only key).** New permission backoff:
  one attempt, then hourly re-probes, plus
  `truenas_exporter_method_permission_denied{method}`. The transport keeps
  only the validated `errname`. Tests prove that the reason and trace text
  never appear in the error and that non-EACCES `-32001` errors do not back
  off. `smart.test.results` is no longer called on this branch.
- **PR #3 (`/healthz` blocked behind `/metrics`).** Already fixed by the
  threaded server and snapshot-served `/metrics`. A new test holds the lock
  with `lock_metrics=True`, blocks one `/metrics` request, and gets `/healthz`
  `200` in under 2 s. The concurrency cap was not adopted (owner decision).
- **PR #4 (dismissed split).** Implemented as new
  `truenas_alert_outstanding*` families instead of a label change. The
  contract diff is additions only: 6 new families (5 alert, 1 permission),
  from 467 to 473.

Checks run (Python 3.12.3, local `.venv`):

- `ruff check`, `mypy`, the metric contract check, both dashboard generators
  with `--check`, `validate_dashboard.py`, and `public_release_audit.py` all
  passed.
- The promtool 3.5.0 lint baseline still has 98 warnings. The new dashboard
  PromQL parses with `promtool promql format`.
- pytest: 412 passed, 92% branch coverage. The same 2 failures as before
  remain, both caused by the absent local `docs/truenas-api/` corpus. For the
  same reason, the API-docs manifest, parity, and 27-review `--check` steps
  cannot run.
- Both `docker compose config` checks passed. `docker build` passed, and the
  image reports `--version` `5.2.0rc1`.

Live check (owner's server, TrueNAS 27 profile, legacy polls, event streams
off, aggregate output only):

- The poll succeeded in 12.6 s (`truenas_up=1`).
- **#5:** 1071 snapshots, and `truenas_snapshot_oldest_timestamp_seconds` is
  non-zero and plausible (405 days old).
- **PR #4:** 7 alerts, 6 dismissed, and `truenas_alert_outstanding=1`. The sum
  of `outstanding_count_by_level` matches.
- **#2: not verified live.** The server has no replication tasks.
- **#1 with the admin key:** no method was denied. A deliberate invalid read
  (`pool.get_instance [987654321]`) returned `code=-32602 [EINVAL]`, which
  confirms that live 27 errors carry `data.errname`.
- **#1 with a least-privilege key** (a dedicated user that is only in
  `truenas_readonly_administrators`, i.e. the `READONLY_ADMIN` role, logged
  in through `auth.login_ex`), over two consecutive polls:
  - Both polls succeeded.
  - Only `interface.checkin_waiting` and `interface.has_pending_changes` were
    denied. Poll 1 sent 2 interface RPCs. Poll 2 sent 0, while
    `truenas_exporter_method_permission_denied` stayed `1` for both methods.
  - `smb.status` works with this key on 27: 3 calls per poll, all session,
    connection and lock counts `0`. Issue #1's private-method EACCES was on
    25.10, where the profile no longer calls `smb.status`.
  - Snapshot and alert results match the admin-key run.

## 2026-11-09: Build without a LICENSE file

- `docker build -t truenas-exporter-license-check:local .`: passed locally.
- `./scripts/validate.sh`: Ruff and mypy passed; pytest reported 398 passed and 2 failed because the local `docs/truenas-api/` documentation and manifest are absent. Validation stopped at pytest; later checks did not run.
