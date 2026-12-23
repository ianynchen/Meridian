"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { activeDomains, type Domain } from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  newDecisionBody,
  newDecisionProblem,
  startNewDecision,
} from "../../../lib/newDecision";
import type { Statement } from "../../../lib/revision";
import { NewDecisionForm } from "../NewDecisionForm";
import {
  useAllCount,
  useProposalCount,
  useUnpinnedCount,
  useWaitingCount,
  Views,
} from "../Views";

type Scope = components["schemas"]["ScopeEntryOut"];

/** What the form offers, read when the page opens. */
type Offer = { scopes: Scope[]; domains: Domain[] };

/** A person writes a decision that no document made. Record puts it in force and opens its
 * page. */
export default function NewDecisionPage() {
  const router = useRouter();
  const proposals = useProposalCount();
  const waits = useWaitingCount();
  const all = useAllCount();
  const unpinned = useUnpinnedCount();
  const [offer, setOffer] = useState<Offer | null>(null);
  const [state, setState] = useState<Statement>(() => startNewDecision([]));
  const [readError, setReadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const first = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const api = createApi();
    Promise.all([api.GET("/decisions/scopes"), api.GET("/domains")])
      .then(([scopes, domains]) => {
        if (!scopes.data || !domains.data)
          return setReadError(errorDetail(scopes.error ?? domains.error));
        const active = activeDomains(domains.data);
        setState(startNewDecision(active));
        setOffer({ scopes: scopes.data, domains: active });
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, []);

  useEffect(() => {
    if (offer) first.current?.focus();
  }, [offer]);

  async function record(scopes: Scope[]) {
    setBusy(true);
    setError("");
    try {
      const { data, error: e } = await createApi().POST("/decisions", {
        body: newDecisionBody(state, scopes),
      });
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
      <div className="head">
        <h1>New decision</h1>
      </div>
      <p className="lead">
        Write a decision that no document made. It is in force when you record
        it.
      </p>
      {offer ? (
        <NewDecisionForm
          state={state}
          scopes={offer.scopes}
          domains={offer.domains}
          stop={newDecisionProblem(state)}
          busy={busy}
          error={error}
          onChange={setState}
          onFirst={(el) => {
            first.current = el;
          }}
          onSubmit={() => record(offer.scopes)}
          onCancel={() => router.push("/decisions/all")}
        />
      ) : readError ? (
        <p role="alert">{readError}</p>
      ) : (
        <p className="lead">Reading the systems and domains…</p>
      )}
    </main>
  );
}
