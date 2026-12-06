"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  countsLine,
  notYetLines,
  offReason,
  sectionState,
  startRule,
} from "@/lib/integrationPlan";
import { Tag } from "../../parts";

type ComponentsOut = components["schemas"]["ComponentsOut"];

/** The confirmation before the run, in the page (not a modal), as the work queue's is. */
function Confirm({
  m,
  busy,
  onWrite,
  onCancel,
}: {
  m: number;
  busy: boolean;
  onWrite: () => void;
  onCancel: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1}>
        Write the integration plan now?
      </h3>
      <p>
        All {m} components have a ratified plan. An agent reads the TDD, the {m}{" "}
        low-level TDDs and the {m} plans, and writes the plan in one run. Code
        checks it, and a review reads it, as for a component plan.
      </p>
      <p>
        The run uses agent budget. A later change of a component plan can send
        the integration plan back to its checks.
      </p>
      <button type="button" disabled={busy} onClick={onWrite}>
        Write it
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}

/** The Plans page's "Integration plan" section (spec "The pages"): the start rule while a
 * component plan is not ratified, then the button, then the plan with its counts. The API
 * decides each rule; a refused start shows its reason. */
export function IntegrationPlan({
  tddId,
  data,
  onChange,
}: {
  tddId: string;
  data: ComponentsOut;
  onChange: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState("");
  const why = useId();
  const write = useRef<HTMLButtonElement>(null);
  const state = sectionState(data);
  const plan = data.integration_plan;
  const notReady = data.integration_ready.not_ready;
  const m = data.components.length;

  async function onWrite() {
    setBusy(true);
    setError("");
    try {
      const { data: run, error: apiError } = await createApi().POST(
        "/documents/{document_id}/integration-plan",
        { params: { path: { document_id: tddId } } },
      );
      if (!run) return setError(errorDetail(apiError));
      setAsking(false);
      setStarted(true);
      onChange();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  function onCancel() {
    setAsking(false);
    setTimeout(() => write.current?.focus());
  }

  return (
    <div className="integration-plan">
      {state !== "exists" && (
        <p className="lead">
          The integration plan writes the system tests: one scenario for each
          key flow of the TDD, and the work orders that build them after the
          component work orders they wait for.
        </p>
      )}
      {plan && (
        <p className="ip-row">
          <Link className="ip-link" href={`/documents/${plan.id}`}>
            Integration plan
          </Link>
          <Tag kind={plan.state === "ratified" ? "ok" : "work"}>
            {plan.state}
          </Tag>
          <span>{countsLine(plan)}</span>
        </p>
      )}
      {state === "blocked" && (
        <>
          {notReady.length > 0 ? (
            <>
              <p>
                It can start when every component has a ratified plan.{" "}
                <strong>
                  {m - notReady.length} of {m}
                </strong>{" "}
                have one. Not yet:
              </p>
              <ul>
                {notYetLines(notReady).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </>
          ) : (
            <p id={why}>
              {startRule(data)}{" "}
              <Link href={`/documents/${tddId}`}>Open the TDD</Link>
            </p>
          )}
          <p className="ip-start">
            <button type="button" disabled aria-describedby={why}>
              Write the integration plan
            </button>
            {notReady.length > 0 && <span id={why}>{offReason(data)}</span>}
          </p>
        </>
      )}
      {state === "ready" &&
        !started &&
        (asking ? (
          <Confirm m={m} busy={busy} onWrite={onWrite} onCancel={onCancel} />
        ) : (
          <p className="ip-start">
            <button
              type="button"
              ref={write}
              disabled={busy}
              onClick={() => setAsking(true)}
            >
              Write the integration plan
            </button>
          </p>
        ))}
      {/* always there, so a screen reader announces the text put in it */}
      <p role="status">
        {started &&
          "The run started. An agent writes the integration plan; its page shows the run."}
      </p>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
