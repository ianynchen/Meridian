"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { scopeBody, selectable } from "../../../lib/scopeChange";
import { Decision } from "../Decision";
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

/** One decision. "Change what it applies to" opens a form; Change records a new decision
 * and the page opens it. */
export default function DecisionPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const proposals = useProposalCount();
  const waits = useWaitingCount();
  const all = useAllCount();
  const unpinned = useUnpinnedCount();
  const [d, setD] = useState<D | null>(null);
  const [readError, setReadError] = useState("");
  const [scopes, setScopes] = useState<Scope[] | null>(null);
  const [scopesError, setScopesError] = useState(false);
  const [selected, setSelected] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const first = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);

  useEffect(() => {
    let live = true;
    setD(null);
    setSelected(null);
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

  // The selectable systems and modules are read when the page opens, so the form has its
  // checkboxes (and the focus its target) from the first open.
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
    return () => {
      live = false;
    };
  }, []);

  const open = selected !== null;
  // The first checkbox takes the focus when the form opens; the button, when it closes.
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
    setSelected(selectable(d.applies, scopes));
  }

  function close() {
    setSelected(null);
    setError("");
    refocus.current = true;
  }

  async function change() {
    if (!selected || !scopes) return;
    setBusy(true);
    setError("");
    try {
      const { data, error: e } = await createApi().POST(
        "/decisions/{decision_id}/scope",
        {
          params: { path: { decision_id: id } },
          body: scopeBody(selected, scopes),
        },
      );
      // On success `busy` stays on until the route changes: no second click.
      if (data) return router.push(`/decisions/${data.decision_id}`);
      setError(errorDetail(e));
    } catch (e) {
      setError(String(e));
    }
    setBusy(false);
  }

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
        <Decision
          d={d}
          formOpen={open}
          ready={scopes !== null}
          scopesError={scopesError}
          onChange={openForm}
        >
          {selected && scopes && (
            <ScopeForm
              scopes={scopes}
              current={selectable(d.applies, scopes)}
              selected={selected}
              busy={busy}
              error={error}
              onToggle={(sid, on) =>
                setSelected(
                  on ? [...selected, sid] : selected.filter((x) => x !== sid),
                )
              }
              onFirst={(el) => {
                first.current = el;
              }}
              onChange={change}
              onCancel={close}
            />
          )}
        </Decision>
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
