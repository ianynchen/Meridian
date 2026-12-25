# The Grafana dashboard (MERIDIAN-252)

## Why

The owner opens Grafana to read latency, errors and successes, and then goes to the trace and the log
lines to find the cause. The data is there (MERIDIAN-247, 248, 253); there is no page that shows it.

## Decided by the owner

- One dashboard with one row for each area (2026-12-24).
- No alerts. Effect: Grafana sends no message; an error shows when a person opens the dashboard.
- No cost panels.
- Standard Grafana JSON in the repository, no format or tool of ours.

## Approaches

| | Trade-off |
|---|---|
| **One dashboard, a row for each area** (chosen) | One time range for all areas, so a slow run and a full processor show side by side. Long when all rows are open. |
| An overview and a dashboard for each area | Short pages, more detail. 7 or 8 files, and a change of page to compare two areas. |

Import by hand, not Git Sync: Git Sync needs a GitHub token that can write to the repository, and this
is one file that rarely changes.

## What the page shows

The top line, always open: successes, errors and the 95% time of requests, runs, agent turns, tools,
database, and calls to GitHub and Plane, over the time range of the page.

| Row | Panels |
|---|---|
| Runs (open) | Successes and errors over time; 95% time for each step; count for each end state; **failed runs** |
| Agent turns and tools | Turns: successes and errors, 95% time for each model, count for each end reason. Tools: errors and 95% time for each tool |
| Requests | Successes and errors over time; the 10 slowest routes; errors for each route and status; **failed requests**; **requests of more than 1 s** |
| Database | Successes and errors, and 95% time, for each operation; **queries of more than 100 ms**; **failed queries** |
| GitHub and Plane | Successes and errors, and 95% time, for each host; errors for each status or error type |
| Page load | 95% LCP and TTFB for each page |
| Processor and memory | The machine, and `serve` itself |
| One trace | The trace and the log lines of the trace id in the field at the top of the page |

**From a number to its cause.** The panels in bold are lists of traces. A click on a line opens its trace
and its log lines in the row "One trace". The time graphs also show example traces as points. Their link
depends on the data source settings of the Grafana, so the lists are the sure way.

**What is an error:** a measurement with `error.type`, and all others are successes. So:
- A request with a 4xx answer (for example 404) is not an error of the server. It shows in its own colour.
- A coding run that ends as `stopped` found a gap in the design. It is not an error; the panel of the
  end states shows it.
- A refused or failed tool call is a tool error, also when its run succeeds.

## The query that counts

A new counter starts at its first value, with no 0 before it, and each start of `serve` makes new
counters (`service.instance.id`). The usual `increase()` misses all that came in the first minute.
Measured on 2026-12-24 with a local Grafana, two starts, 2 failed and 6 good runs: `increase()` gives 0
errors, 2.3 successes and a 95% time of 9.5 s. The query below gives 2, 6 and 50 s.

    last_over_time(M[R]) - (last_over_time(M[7d] offset R) or last_over_time(M[R]) * 0)

It is the last value in the range minus the last value before it, or minus 0 for a counter that is new.
It is correct because one counter never goes back to 0: a new start is a new counter. All counts and all
95% times use it, with `$__range` for a number and `$__interval` (at least 1 minute) for a graph.

**Limit:** 95% times are estimates inside a bucket of the histogram, as in each Grafana.

## Parts

- `grafana/meridian.json`: the dashboard. The data sources are three variables of the page (metrics,
  traces, logs), so the file has no address, no account name and no fixed id, and works in another Grafana.
- `docs/RUNBOOK.md`: how to import it, how to update it, and how to go from an error to its log lines.

No product code changes, so no package gets a new version.

## Tests

- **In the gate:** the file is valid JSON; each metric and attribute that it names is one that the runbook
  lists; it has no fixed data source; no counter is read without the query above.
- **Live, not in CI:** `grafana/otel-lgtm`, Grafana's own image for tests, gets the file and known
  measurements, with the first error in the first minute after a start. Each panel's query goes through
  Grafana's API, and the numbers must be the known ones. No panel may be in error.
- **By eye:** screenshots of the page, with data and with no data.
- **By the owner, in Grafana Cloud:** import; compare with one real run; one failed trace to its lines.

## Not in this work

| Left out | Effect |
|---|---|
| Alerts | See above. |
| A panel "Meridian is off" | A gap in the graphs can be a stop of `serve` or of the machine. |
| Disk, network, load of each agent | Not measured (MERIDIAN-253). |
