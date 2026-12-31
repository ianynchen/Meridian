"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { waitingLine } from "@/lib/decisionResults";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { projectOf } from "@/lib/projects";
import {
  appTestsLine,
  baseCheckOutput,
  briefLine,
  changedLine,
  earlierTestsLine,
  findingCounts,
  findingSource,
  pollsWorkOrder,
  proofLineAt,
  readWorkOrder,
  roundsLine,
  ticketErrorLine,
  tierLine,
  type WorkOrder,
  walkGroups,
  who,
  whyLine,
} from "@/lib/workOrder";
import { useActions } from "./Actions";
import { Breaks } from "./Breaks";
import { Decisions } from "./Decisions";

type Finding = WorkOrder["findings"][number];
type TagKind = components["schemas"]["TagOut"]["kind"];

const Tag = ({
  kind,
  children,
}: {
  kind: TagKind;
  children: React.ReactNode;
}) => <span className={`tag ${kind}`}>{children}</span>;

const POLL_MS = 60000;
const sha7 = (s: string | null) => (s ?? "").slice(0, 7);
const when = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

// the API leaves `dropped` findings out: the page never gets one
const STATE: Record<Exclude<Finding["state"], "dropped">, [TagKind, string]> = {
  open: ["you", "open"],
  disputed: ["work", "disputed"],
  dispute_rejected: ["you", "open · the reviewer kept it"],
  dispute_accepted: ["ok", "dispute accepted"],
  fixed: ["ok", "fixed"],
  overruled: ["none", "overruled"],
  deferred: ["none", "deferred"],
};

const ProvenTag = ({ f }: { f: Finding }) =>
  f.proof && <Tag kind="none">Proven by a run</Tag>;

type ExactProps = { label: string; children: React.ReactNode };

/** Text as it is stored. A long line scrolls in the box, so the box takes the keyboard focus. */
const Box = ({ label, children }: ExactProps) => (
  // biome-ignore lint/a11y/useSemanticElements: a fieldset is for form fields
  // biome-ignore lint/a11y/noNoninteractiveTabindex: the keyboard scrolls it
  <pre tabIndex={0} role="group" aria-label={label}>
    {children}
  </pre>
);

const Exact = ({ label, children }: ExactProps) => (
  <>
    <dt>{label}</dt>
    <dd>
      <Box label={label}>{children}</Box>
    </dd>
  </>
);

/** What the run showed, or why the proof was refused; nothing for a finding with no proof. */
function Proof({ f }: { f: Finding }) {
  if (f.proof_refused)
    return <p className="wo-refused">Proof refused: {f.proof_refused}</p>;
  if (!f.proof) return null;
  const { command, files, line, expected, exit, output } = f.proof;
  const lines = output.split("\n");
  const at = proofLineAt(output, line);
  return (
    <details className="wo-run">
      <summary>The run</summary>
      <dl>
        <Exact label="Command">{command}</Exact>
        {files.map((file) => (
          <Exact key={file.path} label={file.path}>
            {file.text}
          </Exact>
        ))}
        <Exact label="Output">
          {/* each line has its end, or a blank line before the mark would not show */}
          {lines.slice(0, Math.max(at, 0)).map((l) => `${l}\n`)}
          {at >= 0 && (
            <mark>
              <span>Proof line</span>
              {lines[at]}
            </mark>
          )}
          {lines.slice(at + 1).join("\n")}
        </Exact>
      </dl>
      <p>Expected: {expected}</p>
      <p>{exit === null ? "Stopped at the time limit" : `Exit code ${exit}`}</p>
    </details>
  );
}

function FindingView({ f, historyOpen }: { f: Finding; historyOpen: boolean }) {
  const [kind, text] = STATE[f.state as keyof typeof STATE];
  return (
    <li className="wo-finding">
      <p className="wo-fhead">
        <strong>{f.severity === "important" ? "Important" : "Nit"}</strong>
        <span>{findingSource(f.source)}</span>
        <Tag kind={kind}>{text}</Tag>
        <ProvenTag f={f} />
      </p>
      {f.path && (
        <p className="wo-where">
          {f.path}
          {f.line !== null && `:${f.line}`}
        </p>
      )}
      {f.quote && <pre className="wo-quote">{f.quote}</pre>}
      <p className="prose">{f.scenario}</p>
      {f.handed_over && (
        <p className="wo-refused">Given to the other agent: {f.handed_over}</p>
      )}
      <Proof f={f} />
      {f.history.length > 0 && (
        <details open={historyOpen}>
          <summary>History ({f.history.length})</summary>
          <ol className="wo-history">
            {f.history.map((h) => (
              <li key={`${h.at}${h.kind}${h.actor}`}>
                <strong>
                  {who(h.actor)}
                  {h.kind !== "finding" && `, ${h.kind.replace("_", " ")}`}
                </strong>{" "}
                <span className="wo-when">
                  {when(h.at)}
                  {h.sha && ` · ${sha7(h.sha)}`}
                </span>
                {h.text && <span className="wo-htext">{h.text}</span>}
              </li>
            ))}
          </ol>
        </details>
      )}
    </li>
  );
}

function Head({
  v,
  tddId,
  onView,
  reread,
  locked,
  onBusy,
}: {
  v: WorkOrder;
  tddId: string;
  onView: (v: WorkOrder) => void;
  reread: () => Promise<void>;
  locked: boolean;
  onBusy: (busy: boolean) => void;
}) {
  const reasons = v.verdict_reasons.map((r) => r.text).filter(Boolean);
  const { title, asking, mergeButton, panels } = useActions(
    v,
    tddId,
    onView,
    reread,
    locked,
    onBusy,
  );
  const waiting = waitingLine(v.decisions);
  const changed = changedLine(v);
  const why = whyLine(v);
  const ticketError = ticketErrorLine(v);
  const checkOutput = baseCheckOutput(v);
  return (
    <>
      <div className="head">
        <h1 ref={title} tabIndex={-1}>
          {v.title} <span className="id">{v.work_order}</span>
        </h1>
        <div className="act">
          <span role="status">
            <Tag kind={v.tag.kind}>{v.tag.text}</Tag>
            {waiting && (
              <>
                {" "}
                <Tag kind="you">{waiting}</Tag>
              </>
            )}
          </span>
          {mergeButton}
        </div>
      </div>
      {why && (
        <p className="lead dev">
          <span className="why">{why}</span>
        </p>
      )}
      {changed && <p className="lead">{changed}</p>}
      {ticketError && <p role="alert">{ticketError}</p>}
      <dl className="wo-facts">
        <div>
          <dt>Repo</dt>
          <dd>{v.repo}</dd>
        </div>
        <div>
          <dt>Branch</dt>
          <dd className="wo-mono">{v.branch}</dd>
        </div>
        {v.pr_url && (
          <div>
            <dt>Pull request</dt>
            <dd>
              <a href={v.pr_url} target="_blank" rel="noreferrer">
                #{v.pr_number}
              </a>
            </dd>
          </div>
        )}
        {v.ticket_number && v.ticket_url && (
          <div>
            <dt>Ticket</dt>
            <dd>
              <a href={v.ticket_url} target="_blank" rel="noreferrer">
                {v.ticket_number}
              </a>
            </dd>
          </div>
        )}
        {v.head_sha && (
          <div>
            <dt>Head</dt>
            <dd className="wo-mono">{sha7(v.head_sha)}</dd>
          </div>
        )}
        {v.ci && (
          <div>
            <dt>CI</dt>
            <dd>
              {v.ci} on <span className="wo-mono">{sha7(v.head_sha)}</span>
            </dd>
          </div>
        )}
        <div>
          <dt>Model</dt>
          <dd>{tierLine(v)}</dd>
        </div>
        <div>
          <dt>Rounds</dt>
          <dd>{roundsLine(v)}</dd>
        </div>
      </dl>
      {checkOutput && (
        <div className="wo-run">
          <h2>The output of the check command</h2>
          <Box label="The output of the check command">{checkOutput}</Box>
        </div>
      )}
      {reasons.length > 0 && !asking && (
        <ul className="wo-reasons">
          {reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      {panels}
    </>
  );
}

function Brief({ v }: { v: WorkOrder }) {
  const lines = briefLine(v);
  const b = v.brief;
  return (
    <>
      <h2>
        Review brief{" "}
        {b && v.head_sha === b.sha && (
          <span className="id">for {sha7(b.sha)}</span>
        )}
      </h2>
      {lines.map((line) => (
        <p
          key={line}
          className={b ? "id" : "lead"}
          role={
            line.startsWith("The review brief failed") ? "alert" : undefined
          }
        >
          {line}
        </p>
      ))}
      {b && (
        <dl className="wo-brief">
          <dt>What changed</dt>
          <dd>{b.overview}</dd>
          <dt>Tests</dt>
          <dd>{b.tests}</dd>
          <dt>Security</dt>
          <dd>{b.security}</dd>
          <dt>Your effort</dt>
          <dd>
            {b.effort} of 5: {b.effort_why}
          </dd>
        </dl>
      )}
    </>
  );
}

function Walk({ v }: { v: WorkOrder }) {
  const groups = walkGroups(v);
  if (groups.length === 0) return null;
  let n = 0;
  return (
    <>
      <h2>Guided walk</h2>
      {groups.map((g, i) => (
        // the same group name can come twice, so the index is part of the key
        // biome-ignore lint/suspicious/noArrayIndexKey: order is the identity
        <div key={`${g.group}${i}`}>
          {groups.length > 1 && <h3 className="wo-group">{g.group}</h3>}
          <ol className="wo-walk" start={n + 1}>
            {g.steps.map((s) => {
              n += 1;
              return (
                <li key={s.path}>
                  <span className="wo-step">
                    {s.href ? (
                      <a
                        href={s.href}
                        target="_blank"
                        rel="noreferrer"
                        className="wo-mono"
                      >
                        {s.path}
                      </a>
                    ) : (
                      <span className="wo-mono">{s.path}</span>
                    )}{" "}
                    <span className="wo-stat">
                      +{s.added}
                      {s.removed > 0 && ` −${s.removed}`}
                    </span>
                  </span>
                  {s.sentence && <span>{s.sentence}</span>}
                </li>
              );
            })}
          </ol>
        </div>
      ))}
    </>
  );
}

function Findings({ v }: { v: WorkOrder }) {
  const { open, closed } = findingCounts(v);
  const own = v.findings.filter((f) => f.severity !== "pre_existing");
  const opens = own
    .filter((f) => f.open)
    .sort(
      (a, b) =>
        Number(b.severity === "important") - Number(a.severity === "important"),
    );
  const closes = own.filter((f) => !f.open);
  const pre = v.findings.filter((f) => f.severity === "pre_existing");
  const unchecked = Object.entries(v.unchecked).filter(([, l]) => l.length > 0);
  return (
    <>
      <h2>
        Findings{" "}
        <span className="id">
          {open} open · {closed} closed
        </span>
      </h2>
      {opens.length === 0 && <p className="lead">No finding is open.</p>}
      <ul className="wo-findings">
        {opens.map((f, i) => (
          <FindingView key={f.id} f={f} historyOpen={i === 0} />
        ))}
      </ul>
      {closes.length > 0 && (
        <details>
          <summary>Closed findings ({closes.length})</summary>
          <ul className="wo-findings">
            {closes.map((f) => (
              <FindingView key={f.id} f={f} historyOpen={false} />
            ))}
          </ul>
        </details>
      )}
      {pre.length > 0 && (
        <>
          <h3>Pre-existing ({pre.length})</h3>
          <ul className="wo-pre">
            {pre.map((f) => (
              <li key={f.id}>
                <span className="wo-mono">
                  {f.path}
                  {f.line !== null && `:${f.line}`}
                </span>{" "}
                {f.scenario} <ProvenTag f={f} />
                <Proof f={f} />
              </li>
            ))}
          </ul>
        </>
      )}
      {unchecked.length > 0 && (
        <>
          <h3>Not checked</h3>
          <dl className="wo-unchecked">
            {unchecked.map(([lens, lines]) => (
              <div key={lens}>
                <dt>{lens}</dt>
                {lines.map((l) => (
                  <dd key={l}>{l}</dd>
                ))}
              </div>
            ))}
          </dl>
        </>
      )}
    </>
  );
}

function Gate({ v }: { v: WorkOrder }) {
  if (!v.gate) return null;
  const notes = Array.isArray(v.gate.notes) ? (v.gate.notes as string[]) : [];
  return (
    <>
      <h2>
        Gate <span className="id">on {sha7(v.gate_sha)}</span>
      </h2>
      <p>
        Round {String(v.gate.round)} · {String(v.gate.findings)}{" "}
        {v.gate.findings === 1 ? "finding" : "findings"} from the gate.
      </p>
      {notes.length > 0 && (
        <ul>
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </>
  );
}

function Audit({ v }: { v: WorkOrder }) {
  return (
    <details className="wo-audit">
      <summary>Audit trail ({v.events.length} events)</summary>
      <ol>
        {v.events.map((e) => (
          <li key={`${e.at}${e.kind}${e.actor}${JSON.stringify(e.detail)}`}>
            <span className="wo-when">{when(e.at)}</span>
            <strong>{e.kind}</strong>
            <span>{who(e.actor)}</span>
            {e.sha && <span className="wo-mono">{sha7(e.sha)}</span>}
            {Object.keys(e.detail).length > 0 && (
              <span className="wo-detail">
                {appTestsLine(e) ??
                  earlierTestsLine(e) ??
                  JSON.stringify(e.detail)}
              </span>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}

function WorkOrderPage() {
  const { id, workOrder } = useParams<{ id: string; workOrder: string }>();
  const wo = decodeURIComponent(workOrder);
  const tddParam = useSearchParams().get("tdd");
  const [view, setView] = useState<WorkOrder | null>(null);
  const [tddId, setTddId] = useState("");
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  // one panel is open at a time: each part turns the acts of the other one off
  const [acting, setActing] = useState(false);
  const [deciding, setDeciding] = useState(false);

  // only the newest read or press sets the view, so a poll asked before a press cannot undo it
  const asked = useRef(0);

  // the TDD id comes from the link; without it, the project's TDDs are tried in turn
  const read = useCallback(async () => {
    const n = ++asked.current;
    const api = createApi();
    const r = await readWorkOrder(tddParam, {
      listTdds: async () => {
        const { data, error: apiError } = await api.GET("/documents");
        if (!data) throw new Error(errorDetail(apiError));
        return (projectOf(data, id)?.documents ?? [])
          .filter((d) => d.doc_type === "tdd")
          .map((d) => d.id);
      },
      read: async (tdd) => {
        const {
          data,
          response,
          error: apiError,
        } = await api.GET(
          "/documents/{document_id}/development/work/{work_order}",
          { params: { path: { document_id: tdd, work_order: wo } } },
        );
        return {
          data,
          status: response.status,
          message: errorDetail(apiError),
        };
      },
    });
    if (n !== asked.current) return;
    setMissing(r.kind === "missing");
    setError(r.kind === "error" ? r.message : "");
    if (r.kind === "found") {
      setView(r.view);
      setTddId(r.tddId);
    }
  }, [id, tddParam, wo]);

  function show(v: WorkOrder) {
    asked.current += 1;
    setView(v);
  }

  useEffect(() => {
    void read();
  }, [read]);
  const polling = pollsWorkOrder(view);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(read, POLL_MS);
    return () => clearInterval(timer);
  }, [polling, read]);

  const plans = `/projects/${id}/plans`;
  if (missing)
    return (
      <main>
        <p>No run of {wo}.</p>
        <p>
          <Link href={plans}>Back to Plans</Link>
        </p>
      </main>
    );
  if (!view)
    return <main>{error ? <p role="alert">{error}</p> : <p>Loading…</p>}</main>;
  return (
    <main className="wo-page">
      <p className="crumb">
        <Link href="/projects">Projects</Link> / <Link href={plans}>Plans</Link>{" "}
        / {wo}
      </p>
      {error && <p role="alert">{error}</p>}
      <Head
        v={view}
        tddId={tddId}
        onView={show}
        reread={read}
        locked={deciding}
        onBusy={setActing}
      />
      <Decisions
        v={view}
        tddId={tddId}
        onView={show}
        reread={read}
        locked={acting}
        onBusy={setDeciding}
      />
      <Brief v={view} />
      <Walk v={view} />
      <Findings v={view} />
      <Breaks breaks={view.breaks} />
      {view.calls.length > 0 && (
        <>
          <h2>Design calls the agent made</h2>
          <ul>
            {view.calls.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </>
      )}
      <Gate v={view} />
      <Audit v={view} />
    </main>
  );
}

/** The work order page (spec "The page") with the owner's presses on its PR; text only, no HTML
 * from the model. */
export default function Page() {
  return (
    <Suspense
      fallback={
        <main>
          <p>Loading…</p>
        </main>
      }
    >
      <WorkOrderPage />
    </Suspense>
  );
}
