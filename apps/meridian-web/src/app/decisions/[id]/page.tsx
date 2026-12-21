"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { scopeBody } from "../../../lib/scopeChange";
import { Decision } from "../Decision";
import { ScopeForm } from "../ScopeForm";
import {
  useAllCount,
  useProposalCount,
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
  const [d, setD] = useState<D | null>(null);
  const [readError, setReadError] = useState("");
  const [scopes, setScopes] = useState<Scope[]>([]);
  const [selected, setSelected] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const first = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);

  useEffect(() => {
    setD(null);
    setSelected(null);
    createApi()
      .GET("/decisions/{decision_id}", {
        params: { path: { decision_id: id } },
      })
      .then(({ data, error: e, response }) => {
        if (data) setD(data);
        else
          setReadError(
            response.status === 404
              ? "No decision with this id."
              : errorDetail(e),
          );
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, [id]);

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
    if (!d) return;
    opener.current = from;
    setError("");
    setSelected(d.applies.map((a) => a.id));
    createApi()
      .GET("/decisions/scopes")
      .then(({ data, error: e }) => {
        if (data) setScopes(data);
        else setError(errorDetail(e));
      })
      .catch((e: unknown) => setError(String(e)));
  }

  function close() {
    setSelected(null);
    setError("");
    refocus.current = true;
  }

  async function change() {
    if (!selected) return;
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
      if (data) router.push(`/decisions/${data.decision_id}`);
      else setError(errorDetail(e));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <Views current={null} proposals={proposals} waits={waits} all={all} />
      {d ? (
        <Decision d={d} formOpen={open} onChange={openForm}>
          {selected && (
            <ScopeForm
              scopes={scopes}
              current={d.applies.map((a) => a.id)}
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
