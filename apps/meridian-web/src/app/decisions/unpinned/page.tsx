"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { activeDomains, type Domain } from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { scopeBody } from "../../../lib/scopeChange";
import {
  approveBody,
  formState,
  groupRows,
  hasProposal,
  nextId,
  type Pass,
  type Row,
  startDomain,
  withoutRow,
} from "../../../lib/unpinned";
import { DiscardForm } from "../DiscardForm";
import { ScopeForm } from "../ScopeForm";
import { UnpinnedGroups } from "../UnpinnedGroups";
import { UnpinnedPass } from "../UnpinnedPass";
import { UnpinnedRow } from "../UnpinnedRow";
import {
  useAllCount,
  useProposalCount,
  useWaitingCount,
  Views,
} from "../Views";

type Scope = components["schemas"]["ScopeEntryOut"];
type Data = { rows: Row[]; pass: Pass; scopes: Scope[]; domains: Domain[] };

/** The open form: one at a time; `kind` says which. */
type Box = {
  id: string;
  kind: "scope" | "discard";
  selected: string[];
  domain: string;
  reason: string;
};

const POLL_MS = 5000;

/** The view "Not pinned" of Decisions: the long-term decisions in force that name no system
 * and no module, with what the agent proposed. The page makes all the calls. */
export default function UnpinnedPage() {
  const proposals = useProposalCount();
  const waits = useWaitingCount();
  const all = useAllCount();
  const [data, setData] = useState<Data | null>(null);
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [pollError, setPollError] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<{ id: string; text: string } | null>(
    null,
  );
  const opener = useRef<HTMLElement | null>(null);
  const focusId = useRef<string | null | undefined>(undefined);
  const head = useRef<HTMLHeadingElement>(null);
  const first = useRef<HTMLElement | null>(null);

  /** Read the list and the pass again. */
  const reload = useCallback(async () => {
    const { data: list, error } = await createApi().GET("/decisions/unpinned");
    if (!list) throw new Error(errorDetail(error));
    setData((d) => d && { ...d, rows: list.rows, pass: list.pass });
    setPollError("");
    return list;
  }, []);

  useEffect(() => {
    const api = createApi();
    Promise.all([
      api.GET("/decisions/unpinned"),
      api.GET("/decisions/scopes"),
      api.GET("/domains"),
    ])
      .then(([u, scopes, domains]) => {
        if (u.data && scopes.data && domains.data)
          setData({
            rows: u.data.rows,
            pass: u.data.pass,
            scopes: scopes.data,
            domains: activeDomains(domains.data),
          });
        else
          setReadError(errorDetail(u.error ?? scopes.error ?? domains.error));
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, []);

  // While the pass runs the list is read again; it stops when the state is idle.
  const running = data?.pass.state === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(
      () => reload().catch((e: unknown) => setPollError(String(e))),
      POLL_MS,
    );
    return () => clearInterval(t);
  }, [running, reload]);

  // After a row leaves, the focus goes to the next row's first button, else to the head.
  const rowCount = data?.rows.length;
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs when a row has left
  useEffect(() => {
    if (focusId.current === undefined) return;
    const id = focusId.current;
    focusId.current = undefined;
    const b = id
      ? document.querySelector<HTMLElement>(`[data-decision="${id}"] button`)
      : null;
    (b ?? head.current)?.focus();
  }, [rowCount]);

  // A row that has left (a poll) takes its form with it.
  const gone =
    box !== null &&
    data !== null &&
    !data.rows.some((r) => r.decision_id === box.id);
  useEffect(() => {
    if (gone) setBox(null);
  }, [gone]);

  // The first control of a form that has just opened takes the focus.
  const openId = box?.id;
  useEffect(() => {
    if (openId) first.current?.focus();
  }, [openId]);

  function open(r: Row, from: HTMLElement, kind: Box["kind"] = "scope") {
    if (!data) return;
    opener.current = from;
    setFailed(null);
    const p = r.proposal;
    setBox({
      id: r.decision_id,
      kind,
      reason: "",
      selected: p ? p.applies.map((a) => a.id) : [],
      domain: startDomain(
        r,
        data.domains.map((d) => d.name),
      ),
    });
  }

  function close() {
    setBox(null);
    setFailed(null);
    // wait for the form to go, then the button is the one to focus
    setTimeout(() => opener.current?.focus(), 0);
  }

  /** Run one write on a row; on success the row leaves and the focus moves on. */
  async function write(
    r: Row,
    call: () => Promise<{ error?: unknown }>,
  ): Promise<void> {
    if (!data) return;
    setBusy(true);
    setFailed(null);
    try {
      const { error } = await call();
      if (error)
        return setFailed({ id: r.decision_id, text: errorDetail(error) });
      focusId.current = nextId(data.rows, r.decision_id);
      setBox(null);
      setData((d) => d && { ...d, rows: withoutRow(d.rows, r.decision_id) });
      reload().catch((e: unknown) => setPollError(String(e)));
    } catch (e) {
      setFailed({ id: r.decision_id, text: String(e) });
    } finally {
      setBusy(false);
    }
  }

  const scope = (r: Row, body: components["schemas"]["ScopeIn"]) =>
    write(r, () =>
      createApi().POST("/decisions/{decision_id}/scope", {
        params: { path: { decision_id: r.decision_id } },
        body,
      }),
    );

  const discard = (r: Row, reason: string) =>
    write(r, () =>
      createApi().POST("/decisions/{decision_id}/discard", {
        params: { path: { decision_id: r.decision_id } },
        body: { reason },
      }),
    );

  async function propose() {
    setBusy(true);
    setFailed(null);
    try {
      const { error } = await createApi().POST("/decisions/unpinned/propose");
      if (error) setFailed({ id: "", text: errorDetail(error) });
      await reload();
    } catch (e) {
      setFailed({ id: "", text: String(e) });
    } finally {
      setBusy(false);
    }
  }

  const count = data?.rows.length ?? null;
  const views = (
    <Views
      current="unpinned"
      proposals={proposals}
      waits={waits}
      all={all}
      unpinned={count}
    />
  );
  if (!data)
    return (
      <main>
        <div className="head">
          <h1>Decisions</h1>
        </div>
        {views}
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the decisions…</p>
        )}
      </main>
    );

  const f = formState(data.rows, box?.id ?? null, failed, busy);
  const off = f.off;
  return (
    <main>
      <div className="head">
        <h1 ref={head} tabIndex={-1}>
          Decisions
        </h1>
      </div>
      {views}
      <p className="lead">
        These decisions were promoted before a decision had to say what it
        applies to. Each still goes to every agent run. When you approve a row,
        a copy with what it applies to replaces the old decision.
      </p>
      <UnpinnedPass pass={data.pass} busy={off} onPropose={propose} />
      {failed?.id === "" && <p role="alert">{failed.text}</p>}
      {pollError && <p role="alert">{pollError}</p>}
      <UnpinnedGroups
        groups={groupRows(data.rows)}
        row={(r) => (
          <UnpinnedRow
            key={r.decision_id}
            r={r}
            busy={off}
            error={f.rowError(r.decision_id)}
            onApprove={() => r.proposal && scope(r, approveBody(r.proposal))}
            onOpen={(from) => open(r, from)}
            onDiscard={(from) => open(r, from, "discard")}
          >
            {f.open === r && box?.kind === "discard" && (
              <DiscardForm
                reason={box.reason}
                busy={busy}
                error={f.formError}
                onReason={(reason) => setBox({ ...box, reason })}
                onFirst={(el) => {
                  first.current = el;
                }}
                onDiscard={() => discard(r, box.reason.trim())}
                onCancel={close}
              />
            )}
            {f.open === r && box?.kind === "scope" && (
              <ScopeForm
                scopes={data.scopes}
                current={[]}
                selected={box.selected}
                busy={busy}
                error={f.formError}
                domains={data.domains.length > 0 ? data.domains : undefined}
                heading={
                  hasProposal(r)
                    ? "Change what it applies to"
                    : "Choose what it applies to"
                }
                submit={hasProposal(r) ? "Change" : "Choose"}
                domain={box.domain}
                onDomain={(domain) => setBox({ ...box, domain })}
                onToggle={(sid, on) =>
                  setBox({
                    ...box,
                    selected: on
                      ? [...box.selected, sid]
                      : box.selected.filter((x) => x !== sid),
                  })
                }
                onFirst={(el) => {
                  first.current = el;
                }}
                onChange={() =>
                  scope(r, {
                    ...scopeBody(box.selected, data.scopes),
                    ...(box.domain ? { domain: box.domain } : {}),
                  })
                }
                onCancel={close}
              />
            )}
          </UnpinnedRow>
        )}
      />
    </main>
  );
}
