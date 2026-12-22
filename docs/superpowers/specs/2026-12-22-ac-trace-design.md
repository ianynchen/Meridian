# Each acceptance criterion has a path to a work order (MERIDIAN-237)

Date: 2026-12-22. Owner decision: option A, one end-to-end check at the last plan gate.

## The problem

The trace from an acceptance criterion (AC) of the FRD to a work order has these links.
Code checks each link at a Ratify gate (`ref-uncovered`, `criterion-not-proven`):

| Link | Checked where |
|---|---|
| Each FR has an AC | FRD |
| The TDD realizes each FR | TDD |
| Each AC of an FR that a low-level TDD realizes is in a scenario of that component, or in its `proven_elsewhere` | low-level TDD |
| Each scenario of a component is the `proof` of a work order | plan |
| Each `proven_elsewhere` criterion is in a system scenario | integration plan |
| Each system scenario is the `proof` of an integration work order | integration plan |

One link has no check: **no rule says that each FR is realized by a low-level TDD.**
`low-level-tdd.design-summary.realizes` is optional, and each low-level TDD decides alone
which FRs its component realizes.

Example. The FRD has REQ-PRI-004 with AC-PRI-004.1 and AC-PRI-004.2. The TDD realizes it
with two components. Each low-level TDD assumes that the other component realizes
REQ-PRI-004, so no one names it. Each document passes its gate. No scenario and no work
order proves AC-PRI-004.1. The build is "complete" and the criterion was never tested.

A second way to the same result: a component has a ratified low-level TDD, but its plan is
not ratified when the integration plan is ratified. Its scenarios are then in no work order
that the queue reads.

## The design

The integration plan is the last plan of a TDD: the queue does not build without it, and its
gate reads the ratified low-level TDDs and plans of all components (`ratified_parts`). Its
gate gets one more check, **I8**.

For each AC of the FRD, in the FRD's order, a path exists when one of these is true:

1. A system scenario of the integration plan names the AC in `criteria`. (The gate already
   makes each system scenario the `proof` of an integration work order.)
2. A component has a ratified plan, and a work order of that plan has in `proof` a scenario
   of the component's ratified low-level TDD that names the AC in `requirements`.

An AC with no path is one finding with the code `criterion-no-path`. It names the AC and the
cause, so the owner knows which document to correct:

- `AC-PRI-004.1 has no path to a work order: no ratified low-level TDD realizes REQ-PRI-004`
- `AC-PRI-004.1 has no path to a work order: the plan of the Converter adapter is not ratified`
- `AC-PRI-004.1 has no path to a work order: no scenario that a work order proves names it`

An AC that `criterion-not-proven` already reports gets no second finding.

The finding goes where the other integration findings go, with no new wiring: it refuses
Ratify of the integration plan, and a draft or revise run of the integration plan gets it as
a coverage gap. The agent can correct it there only by a system scenario that proves the AC;
the other corrections are in a low-level TDD or a plan, which the owner starts.

## Components

- `application/docmodel/trace.py` (new): one pure function that finds the ACs with no path.
  It reads the FRD, the parts and the ids that the system scenarios prove. It knows nothing
  of findings, gates or the integration plan's sections.
- `application/docmodel/integration.py`: `check_integration` calls it and makes the
  `criterion-no-path` findings; `INTEGRATION_CODES` and `describe_integration_checks` gain
  the new rule.

No change to the document model (v30 stays), the database, the API or the web.

## Not built

- Early rules at each gate (option B of the ticket). Add them if a trial shows that late
  findings cost much rework.
- NFRs. Their trace has its own checks (`nfr-conformance`).
