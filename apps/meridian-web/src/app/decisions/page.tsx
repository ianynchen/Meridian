"use client";

import { useEffect, useRef, useState } from "react";
import { activeDomains, type Domain } from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { body, type FormState, initial, problem } from "../../lib/promotion";
import { PromotionForm } from "./PromotionForm";
import {
  useAllCount,
  useProposalCount,
  useUnpinnedCount,
  Views,
} from "./Views";
import { WaitingRow } from "./WaitingRow";

type Waiting = components["schemas"]["WaitingOut"];
type Scope = components["schemas"]["ScopeEntryOut"];
type Target = components["schemas"]["RelationTargetOut"];

/** What the page reads: the waiting decisions, the systems and modules a decision may apply
 * to, and the domains. */
type Data = { waiting: Waiting[]; scopes: Scope[]; domains: Domain[] };

/** The open form: one at a time; while it is open, every Review is off. `targets` is null
 * while the decisions it may relate to are read. */
type Box = {
  w: Waiting;
  state: FormState;
  reason: string;
  targets: Target[] | null;
  targetsError: string;
};

/** The view "Waits on you" of Decisions: each decision that an agent recorded and nobody
 * promoted or declined. The page makes all the calls; a write reads the list again. */
export default function DecisionsPage() {
  const proposals = useProposalCount();
  const all = useAllCount();
  const unpinned = useUnpinnedCount();
  const [data, setData] = useState<Data | null>(null);
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const head = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const api = createApi();
    Promise.all([
      api.GET("/decisions/waiting"),
      api.GET("/decisions/scopes"),
      api.GET("/domains"),
    ])
      .then(([waiting, scopes, domains]) => {
        if (waiting.data && scopes.data && domains.data)
          setData({
            waiting: waiting.data,
            scopes: scopes.data,
            domains: activeDomains(domains.data),
          });
        else
          setReadError(
            errorDetail(waiting.error ?? scopes.error ?? domains.error),
          );
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, []);

  // The focus goes back to the opener once it is on again; a promoted decision takes its
  // button away, so the focus goes to the head.
  useEffect(() => {
    if (refocus.current && box === null && !busy) {
      refocus.current = false;
      (opener.current?.isConnected ? opener.current : head.current)?.focus();
    }
  }, [box, busy]);

  // The first control of a form that has just opened takes the focus.
  const first = useRef<HTMLElement | null>(null);
  const openId = box?.w.decision_id;
  useEffect(() => {
    if (openId) first.current?.focus();
  }, [openId]);

  function close() {
    setBox(null);
    setBoxError("");
    refocus.current = true;
  }

  function review(w: Waiting, from: HTMLElement) {
    if (!data) return;
    opener.current = from;
    setBoxError("");
    setBox({
      w,
      state: initial(w, data.domains),
      reason: "",
      targets: null,
      targetsError: "",
    });
    // a late failure must not land in another form
    const fail = (text: string) =>
      setBox((b) => (b?.w === w ? { ...b, targetsError: text } : b));
    createApi()
      .GET("/decisions/{decision_id}/targets", {
        params: { path: { decision_id: w.decision_id } },
      })
      .then(({ data: t, error }) => {
        if (t) setBox((b) => (b?.w === w ? { ...b, targets: t } : b));
        else fail(errorDetail(error));
      })
      .catch((e: unknown) => fail(String(e)));
  }

  /** Run one write; when it is done the list is read again and the form closes. */
  async function act(call: () => Promise<{ error?: unknown }>) {
    setBusy(true);
    setBoxError("");
    try {
      const { error } = await call();
      if (error) return setBoxError(errorDetail(error));
      const { data: list, error: readErr } =
        await createApi().GET("/decisions/waiting");
      if (!list) return setBoxError(errorDetail(readErr));
      setData((d) => d && { ...d, waiting: list });
      close();
    } catch (e) {
      setBoxError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!data)
    return (
      <main>
        <div className="head">
          <h1>Decisions</h1>
        </div>
        <Views
          current="waits"
          proposals={proposals}
          waits={null}
          all={all}
          unpinned={unpinned}
        />
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the decisions…</p>
        )}
      </main>
    );

  const off = busy || box !== null;
  const path = (w: Waiting) => ({
    params: { path: { decision_id: w.decision_id } },
  });
  return (
    <main>
      <div className="head">
        <h1 ref={head} tabIndex={-1}>
          Decisions
        </h1>
      </div>
      <Views
        current="waits"
        proposals={proposals}
        waits={data.waiting.length}
        all={all}
        unpinned={unpinned}
      />
      <p className="lead">
        Each decision that an agent recorded from a ratified document. You
        confirm what it applies to, its domain and its relation, and promote it.
      </p>
      {data.waiting.length === 0 ? (
        <p className="lead">No decision waits on you.</p>
      ) : (
        <ul className="projects">
          {data.waiting.map((w) => (
            <WaitingRow
              key={w.decision_id}
              w={w}
              busy={off}
              onReview={(from) => review(w, from)}
            >
              {box?.w === w && (
                <PromotionForm
                  w={w}
                  domains={data.domains}
                  scopes={data.scopes}
                  targets={box.targets}
                  targetsError={box.targetsError}
                  onFirst={(el) => {
                    first.current = el;
                  }}
                  state={box.state}
                  reason={box.reason}
                  busy={busy}
                  error={boxError}
                  onChange={(state) => setBox({ ...box, state })}
                  onReason={(reason) => setBox({ ...box, reason })}
                  onPromote={() => {
                    if (problem(box.state, box.targets) || w.domain_open)
                      return;
                    act(() =>
                      createApi().POST("/decisions/{decision_id}/promotion", {
                        ...path(w),
                        body: body(box.state, data.scopes),
                      }),
                    );
                  }}
                  onDecline={() =>
                    act(() =>
                      createApi().POST("/decisions/{decision_id}/decline", {
                        ...path(w),
                        body: { reason: box.reason.trim() },
                      }),
                    )
                  }
                  onCancel={close}
                />
              )}
            </WaitingRow>
          ))}
        </ul>
      )}
    </main>
  );
}
