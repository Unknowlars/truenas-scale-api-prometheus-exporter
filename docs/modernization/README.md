# Modernization verification

## 2026-12-11: Upstream issues #1, #2, #5 and PRs #3, #4

Evidence is **mocked and local only**. No live TrueNAS check was run, because
no credentials were available in the session.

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
- Pending: a bounded live read-only check (one exporter poll with aggregate
  output only) for #5, #2, #1 and PR #4 on the real server.

## 2026-11-09: Build without a LICENSE file

- `docker build -t truenas-exporter-license-check:local .`: passed locally.
- `./scripts/validate.sh`: Ruff and mypy passed; pytest reported 398 passed and 2 failed because the local `docs/truenas-api/` documentation and manifest are absent. Validation stopped at pytest; later checks did not run.
