"use client";

import { useEffect, useRef, useState } from "react";
import {
  activeDomains,
  canApprove,
  type Domain,
  type Domains,
  proposalCount,
} from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  useAllCount,
  useUnpinnedCount,
  useWaitingCount,
  Views,
} from "../Views";
import { ApproveForm } from "./ApproveForm";
import { DefinitionForm } from "./DefinitionForm";
import { DomainTable } from "./DomainTable";
import { ProposalItem } from "./ProposalItem";
import { UseExistingForm } from "./UseExistingForm";

type Proposal = components["schemas"]["ProposalOut"];

/** What is open in the page: one box at a time; while it is open, every opener is off. */
type Box =
  | { kind: "approve" | "use"; proposal: Proposal }
  | { kind: "edit"; domain: Domain };

const BAD_NAME =
  "A name starts with a letter and has at most 40 letters (a to z), digits or hyphens. The definition cannot be empty.";

/** The Domains view of Decisions: the proposed domains that wait for an answer, and the
 * registered domains. Each write returns the new list, which the page shows. */
export default function DomainsPage() {
  const [data, setData] = useState<Domains | null>(null);
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const head = useRef<HTMLHeadingElement>(null);
  const waits = useWaitingCount();
  const all = useAllCount();
  const unpinned = useUnpinnedCount();

  useEffect(() => {
    createApi()
      .GET("/domains")
      .then(({ data: d, error }) => {
        if (d) setData(d);
        else setReadError(errorDetail(error));
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, []);

  function open(b: Box, from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setBox(b);
  }

  function close() {
    setBox(null);
    setBoxError("");
    refocus.current = true;
  }
  // The focus goes back to the opener once it is on again; an answered proposal takes its
  // buttons away, so the focus goes to the head.
  useEffect(() => {
    if (refocus.current && box === null && !busy) {
      refocus.current = false;
      (opener.current?.isConnected ? opener.current : head.current)?.focus();
    }
  }, [box, busy]);

  /** Run one write; it returns the new lists. */
  async function act(call: () => Promise<{ data?: Domains; error?: unknown }>) {
    setBusy(true);
    setBoxError("");
    try {
      const { data: d, error } = await call();
      if (d) {
        setData(d);
        close();
      } else setBoxError(errorDetail(error));
    } catch (e) {
      setBoxError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const proposalPath = (p: Proposal) => ({
    params: { path: { proposal_id: p.id } },
  });

  if (!data)
    return (
      <main>
        <div className="head">
          <h1>Decisions</h1>
        </div>
        <Views
          current="domains"
          proposals={null}
          waits={waits}
          all={all}
          unpinned={unpinned}
        />
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the domains…</p>
        )}
      </main>
    );

  const off = busy || box !== null;
  return (
    <main>
      <div className="head">
        <h1 ref={head} tabIndex={-1}>
          Decisions
        </h1>
      </div>
      <Views
        current="domains"
        proposals={proposalCount(data)}
        waits={waits}
        all={all}
        unpinned={unpinned}
      />

      <section>
        <h2>Proposed</h2>
        {data.proposals.length === 0 ? (
          <p className="lead">No proposed domains.</p>
        ) : (
          <ul className="projects">
            {data.proposals.map((p) => (
              <ProposalItem
                key={p.id}
                p={p}
                busy={off}
                onApprove={(from) =>
                  open({ kind: "approve", proposal: p }, from)
                }
                onUse={(from) => open({ kind: "use", proposal: p }, from)}
              />
            ))}
          </ul>
        )}
        {box?.kind === "approve" && (
          <ApproveForm
            p={box.proposal}
            busy={busy}
            error={boxError}
            onSubmit={(v) => {
              if (!canApprove(v.name, v.definition))
                return setBoxError(BAD_NAME);
              act(() =>
                createApi().POST("/domains/proposals/{proposal_id}/approve", {
                  ...proposalPath(box.proposal),
                  body: { name: v.name, definition: v.definition },
                }),
              );
            }}
            onCancel={close}
          />
        )}
        {box?.kind === "use" && (
          <UseExistingForm
            domains={activeDomains(data)}
            busy={busy}
            error={boxError}
            onSubmit={(v) =>
              act(() =>
                createApi().POST(
                  "/domains/proposals/{proposal_id}/use-existing",
                  { ...proposalPath(box.proposal), body: { domain: v.domain } },
                ),
              )
            }
            onCancel={close}
          />
        )}
      </section>

      <section>
        <h2>Domains</h2>
        {data.domains.length === 0 ? (
          <p className="lead">No registered domains.</p>
        ) : (
          <DomainTable
            domains={data.domains}
            busy={off}
            onEdit={(domain, from) => open({ kind: "edit", domain }, from)}
          />
        )}
        {box?.kind === "edit" && (
          <DefinitionForm
            domain={box.domain}
            busy={busy}
            error={boxError}
            onSubmit={(v) =>
              act(() =>
                createApi().PUT("/domains/{name}", {
                  params: { path: { name: box.domain.name } },
                  body: { definition: v.definition },
                }),
              )
            }
            onCancel={close}
          />
        )}
      </section>
    </main>
  );
}
