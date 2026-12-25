# Grafana dashboard Implementation Plan (MERIDIAN-252)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One Grafana dashboard file that shows successes, errors and latency of Meridian and leads to the trace and its log lines.

**Architecture:** One standard dashboard JSON; its data sources are variables. A gate test checks the file against the runbook; a live test runs each query in Grafana's own test image with known measurements.

**Tech Stack:** Grafana dashboard JSON, PromQL, TraceQL, LogQL, pytest, `grafana/otel-lgtm`.

**Spec:** `docs/superpowers/specs/2026-12-24-grafana-dashboard-design.md`

## Global Constraints

- No alerts, no cost panels, no product code change, no version change.
- No fixed data source id, address or account name in the file.
- Every count and 95% time uses `last_over_time(M[R]) - (last_over_time(M[7d] offset R) or last_over_time(M[R]) * 0)`.
- An error is a measurement with `error.type`.
- The live test runs only when asked for, never in CI. Only `_test` databases.

## Review Focus

- The first error in the first minute after a start shows as 1 (live test).
- No measurements at all: a count of errors shows 0 when there are successes, and "No data" is not a broken panel (screenshot with no data).
- The machine sleeps at the start of the time range: the count must not add what came before it (live test, a gap).
- Two starts of `serve` in one range: the counts add up (live test).
- The trace field is empty: the log panel is empty; the trace panel has Grafana's red mark, which the runbook explains (by eye).

### Task 1: the dashboard file and its tests

**Files:**
- Create: `grafana/meridian.json`
- Test: `packages/meridian-core/tests/unit/test_grafana_dashboard.py`, `packages/meridian-core/tests/live/test_grafana_live.py`

- [ ] Write the unit test: valid JSON; panel ids unique; each data source is `${metrics}`, `${traces}` or `${logs}`; each metric name in a query comes from a metric of the runbook's table; no `increase(` or `rate(`; each `_count` or `_bucket` is read with the query above. See it fail (no file).
- [ ] Write the live test: start the image, send known measurements from two instances (a first error in the first export), import through `POST /api/dashboards/db`, run each panel's queries through `POST /api/ds/query`; no query in error; the numbers of the top line are the known ones. See it fail.
- [ ] Make the file with the rows and panels of the spec.
- [ ] Both tests pass. Screenshots with data and without data.
- [ ] Commit.

### Task 2: the runbook

**Files:** Modify `docs/RUNBOOK.md` (a section "The dashboard" after "Metrics"), `CHANGELOG.md`.

- [ ] Import, update, and the way from an error to its log lines, with the names of Grafana's own buttons as seen in the image.
- [ ] Commit.

Then: an independent review of the whole branch, the full gate, the PR.
