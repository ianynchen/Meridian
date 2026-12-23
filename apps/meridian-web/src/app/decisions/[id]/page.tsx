"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { activeDomains, type Domain } from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  type OldDecision,
  type RevisionState,
  revisionBody,
  revisionProblem,
  startRevision,
  withRelation,
} from "../../../lib/revision";
import { scopeBody, selectable } from "../../../lib/scopeChange";
import { Decision } from "../Decision";
import { Deferrals } from "../Deferrals";
import { ReviseForm } from "../ReviseForm";
import { ScopeForm } from "../ScopeForm";
import {
  useAllCount,
  useProposalCount,
  useUnpinnedCount,
  useWaitingCount,
  Views,
} from "../Views";

type D = components["schemas"]["DecisionPageOut"];
type Scope = components["schemas"]["ScopeEntryOut"];

/** The open form: one at a time. */
type Form =
  | { kind: "scope"; selected: string[] }
  | { kind: "revise"; state: RevisionState };

const oldDecision = (d: D, scopes: Scope[]): OldDecision => ({
  outcome: d.outcome,
  scenario: d.scenario,
  reasoning: d.reasoning,
  domain: d.domain,
  applies: selectable(d.applies, scopes),
});

/** One decision. "Change what it applies to" and "Change this decision" (also `?change=1`, the
 * link of a finding) open a form; Change records a new decision and the page opens it. */
function DecisionPage() {
  const { id } = useParams<{ id: string }>();
  const asked = useSearchParams().get("change") === "1";
  const router = useRouter();
  const proposals = useProposalCount();
  const waits = useWaitingCount();
  const all = useAllCount();
  const unpinned = useUnpinnedCount();
  const [d, setD] = useState<D | null>(null);
  const [readError, setReadError] = useState("");
  const [scopes, setScopes] = useState<Scope[] | null>(null);
  const [scopesError, setScopesError] = useState(false);
  const [domains, setDomains] = useState<Domain[] | null>(null);
  const [domainsError, setDomainsError] = useState(false);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const first = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const reviseButton = useRef<HTMLButtonElement | null>(null);
  const openedFor = useRef("");

  useEffect(() => {
    let live = true;
    setD(null);
    setForm(null);
    setBusy(false);
    setError("");
    setReadError("");
    createApi()
      .GET("/decisions/{decision_id}", {
        params: { path: { decision_id: id } },
      })
      .then(({ data, error: e, response }) => {
        if (!live) return;
        if (data) setD(data);
        else
          setReadError(
            response.status === 404
              ? "No decision with this id."
              : errorDetail(e),
          );
      })
      .catch((e: unknown) => live && setReadError(String(e)));
    return () => {
      live = false;
    };
  }, [id]);

  // What a form offers is read when the page opens, so the form has its choices (and the focus
  // its target) from the first open.
  useEffect(() => {
    let live = true;
    createApi()
      .GET("/decisions/scopes")
      .then(({ data }) => {
        if (!live) return;
        if (data) setScopes(data);
        else setScopesError(true);
      })
      .catch(() => live && setScopesError(true));
    createApi()
      .GET("/domains")
      .then(({ data }) => {
        if (!live) return;
        if (data) setDomains(activeDomains(data));
        else setDomainsError(true);
      })
      .catch(() => live && setDomainsError(true));
    return () => {
      live = false;
    };
  }, []);

  const open = form !== null;
  // The first control takes the focus when the form opens; the button, when it closes.
  useEffect(() => {
    if (open) first.current?.focus();
    else if (refocus.current) {
      refocus.current = false;
      opener.current?.focus();
    }
  }, [open]);

  function openForm(from: HTMLElement) {
    if (!d || !scopes) return;
    opener.current = from;
    setError("");
    setForm({ kind: "scope", selected: selectable(d.applies, scopes) });
  }

  const openRevision = useCallback(() => {
    // `d` is still the decision before, for one render after the route changed.
    if (!d?.in_force || d.decision_id !== id || !scopes || !domains)
      return false;
    opener.current = reviseButton.current;
    setError("");
    setForm({
      kind: "revise",
      state: startRevision(oldDecision(d, scopes), domains),
    });
    return true;
  }, [d, id, scopes, domains]);

  // A link opens the form one time: Cancel keeps it closed.
  useEffect(() => {
    if (asked && openedFor.current !== id && openRevision())
      openedFor.current = id;
  }, [asked, id, openRevision]);

  function close() {
    setForm(null);
    setError("");
    refocus.current = true;
  }

  /** Send the open form; the page of the new decision opens. */
  async function change() {
    if (!form || !scopes) return;
    setBusy(true);
    setError("");
    const api = createApi();
    const params = { path: { decision_id: id } };
    try {
      const { data, error: e } =
        form.kind === "scope"
          ? await api.POST("/decisions/{decision_id}/scope", {
              params,
              body: scopeBody(form.selected, scopes),
            })
          : await api.POST("/decisions/{decision_id}/revision", {
              params,
              body: revisionBody(form.state, scopes),
            });
      // On success `busy` stays on until the route changes: no second click.
      if (data) return router.push(`/decisions/${data.decision_id}`);
      setError(errorDetail(e));
    } catch (e) {
      setError(String(e));
    }
    setBusy(false);
  }

  const onFirst = (el: HTMLElement | null) => {
    first.current = el;
  };
  return (
    <main>
      <Views
        current={null}
        proposals={proposals}
        waits={waits}
        all={all}
        unpinned={unpinned}
      />
      {d ? (
        <>
          <Decision
            d={d}
            formOpen={open}
            ready={scopes !== null}
            scopesError={scopesError}
            onChange={openForm}
            canRevise={scopes !== null && domains !== null}
            domainsError={domainsError}
            onRevise={openRevision}
            reviseButton={reviseButton}
          >
            {form?.kind === "scope" && scopes && (
              <ScopeForm
                scopes={scopes}
                current={selectable(d.applies, scopes)}
                selected={form.selected}
                busy={busy}
                error={error}
                onToggle={(sid, on) =>
                  setForm({
                    kind: "scope",
                    selected: on
                      ? [...form.selected, sid]
                      : form.selected.filter((x) => x !== sid),
                  })
                }
                onFirst={onFirst}
                onChange={change}
                onCancel={close}
              />
            )}
            {form?.kind === "revise" && scopes && domains && (
              <ReviseForm
                state={form.state}
                scopes={scopes}
                domains={domains}
                stop={revisionProblem(form.state, oldDecision(d, scopes))}
                busy={busy}
                error={error}
                onChange={(state) => setForm({ kind: "revise", state })}
                onRelation={(relation) =>
                  setForm({
                    kind: "revise",
                    state: withRelation(
                      form.state,
                      relation,
                      oldDecision(d, scopes),
                    ),
                  })
                }
                onFirst={onFirst}
                onSubmit={change}
                onCancel={close}
              />
            )}
          </Decision>
          {d.in_force && <Deferrals key={id} decisionId={id} />}
        </>
      ) : readError ? (
        <>
          <p role="alert">{readError}</p>
          <p>
            <Link href="/decisions/all">All decisions</Link>
          </p>
        </>
      ) : (
        <p className="lead">Reading the decision…</p>
      )}
    </main>
  );
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <main>
          <p className="lead">Reading the decision…</p>
        </main>
      }
    >
      <DecisionPage />
    </Suspense>
  );
}
