"use client";

import Link from "next/link";
import { Fragment, useEffect, useId, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  closedTag,
  confirmLine,
  docLabel,
  PART,
  ratingTag,
  systemReviewLines,
} from "@/lib/systemReview";
import { Tag } from "../../parts";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Finding = components["schemas"]["PlanFindingOut"];

/** The confirmation before the run, in the page (not a modal), as the work queue's is. */
function Confirm({
  data,
  busy,
  onReview,
  onCancel,
}: {
  data: ComponentsOut;
  busy: boolean;
  onReview: () => void;
  onCancel: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h4 id={id} ref={heading} tabIndex={-1}>
        Review all plans now?
      </h4>
      <p>{confirmLine(data)}</p>
      <p>
        The run uses agent budget. The integration plan can be ratified only
        after a review that read the current plans, with no blocking finding
        open.
      </p>
      <button type="button" disabled={busy} onClick={onReview}>
        Review
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}

/** A finding: its tag, its item id as a link to the item, its note; a closed one with its
 * reason. */
function FindingRow({ f, closed }: { f: Finding; closed?: boolean }) {
  const tag = closed ? closedTag(f) : ratingTag(f);
  return (
    <li>
      <Tag kind={tag.kind}>{tag.text}</Tag>{" "}
      <Link href={`/documents/${f.document_id}#block-${f.block_id}`}>
        {f.item ?? "the item"}
      </Link>{" "}
      {f.note}
      {closed && f.state === "rejected" && f.reason && (
        <span className="sr-reason">Reason: {f.reason}</span>
      )}
    </li>
  );
}

/** The Integration plan section's part "Review of all plans" (spec "The pages"). The API
 * decides the start rule; a refused start shows its reason. */
export function SystemReview({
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
  const [error, setError] = useState("");
  const why = useId();
  const title = useId();
  const start = useRef<HTMLButtonElement>(null);
  const l = systemReviewLines(data);
  if (!l) return null;

  async function onReview() {
    setBusy(true);
    setError("");
    try {
      const { data: run, error: apiError } = await createApi().POST(
        "/documents/{document_id}/system-review",
        { params: { path: { document_id: tddId } } },
      );
      if (!run) return setError(errorDetail(apiError));
      setAsking(false);
      onChange();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  function onCancel() {
    setAsking(false);
    setTimeout(() => start.current?.focus());
  }

  return (
    <section className="system-review" id={PART} aria-labelledby={title}>
      <h3 id={title}>Review of all plans</h3>
      {!l.reviewed && (
        <p className="lead">
          An agent reads each place where one component depends on another: the
          contract in the TDD, the design of both components, and the work
          orders on both sides with their waves. It also reads each system
          scenario against the designs. Each finding goes on the document that
          must change.
        </p>
      )}
      {l.failed && <p>{l.failed}</p>}
      {l.reviewed && (
        <p className="ip-row">
          <span>{l.reviewed}</span>
          {l.tag && <Tag kind={l.tag.kind}>{l.tag.text}</Tag>}
          {l.counts && <span>{l.counts}</span>}
        </p>
      )}
      {l.changed.length > 0 && (
        <p>
          {l.changed.map((d, i) => (
            <Fragment key={d.id}>
              {i === 0
                ? "The "
                : i === l.changed.length - 1
                  ? " and the "
                  : ", the "}
              <Link href={`/documents/${d.id}`}>{docLabel(d)}</Link>
            </Fragment>
          ))}{" "}
          changed after this review. The integration plan can be ratified only
          after a new review.
        </p>
      )}
      {l.groups.map((g) => (
        <div key={g.id} className="sr-group">
          <p>
            <Link className="ip-link" href={g.href}>
              {g.name}
            </Link>{" "}
            <span className="sr-meta">· {g.meta}</span>
          </p>
          <ul className="sr-findings">
            {g.findings.map((f) => (
              <FindingRow key={`${f.document_id} ${f.block_id}`} f={f} />
            ))}
          </ul>
        </div>
      ))}
      {l.closed && (
        <details className="sr-closed">
          <summary>{l.closed}</summary>
          <ul className="sr-findings">
            {data.system_review?.closed.map((f) => (
              <FindingRow key={`${f.document_id} ${f.block_id}`} f={f} closed />
            ))}
          </ul>
        </details>
      )}
      {l.button &&
        (asking ? (
          <Confirm
            data={data}
            busy={busy}
            onReview={onReview}
            onCancel={onCancel}
          />
        ) : (
          <p className="ip-start">
            <button
              type="button"
              ref={start}
              disabled={busy || l.button.off !== null}
              aria-describedby={l.button.off ? why : undefined}
              onClick={() => setAsking(true)}
            >
              {l.button.text}
            </button>
            {l.button.off && <span id={why}>{l.button.off}</span>}
          </p>
        ))}
      {/* always there, so a screen reader announces the text put in it */}
      <p role="status">{l.running}</p>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
