"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import {
  announcement,
  type EvolveState,
  evolveState,
  type Readiness,
} from "@/lib/improvement";
import { oneAtATime, readReadiness, startImprovement } from "@/lib/promptsApi";
import { EvolvePanel } from "./EvolvePanel";
import { useDismiss } from "./useDismiss";
import { improvementChanged, useWatched } from "./useWatched";

const runs = (r: Readiness) => r.running !== null;

/** The button "Evolve" of the site header. It shows nothing while its state is not known. */
export function Evolve() {
  const { data, error } = useWatched(readReadiness, runs, usePathname());
  return data && !error ? <EvolveGroup r={data} /> : null;
}

/** The words, which open the page "Prompts", and the button with its panel or the progress. */
export function EvolveGroup({ r }: { r: Readiness }) {
  const state = evolveState(r);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [start] = useState(() => oneAtATime(startImprovement));
  const group = useRef<HTMLDivElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const said = useAnnouncement(state);

  /** A start that is sent keeps the panel, for the reason of a refusal. */
  function close() {
    if (busy) return;
    setOpen(false);
    if (error) improvementChanged(); // it was refused: the header is out of date
    setError("");
  }
  useDismiss(
    open,
    group,
    () => {
      close();
      if (!busy) button.current?.focus();
    },
    close,
  );

  async function press() {
    setBusy(true);
    setError("");
    const refused = await start();
    setBusy(false);
    setError(refused);
    if (refused) return;
    setOpen(false);
    link.current?.focus(); // the button leaves
    improvementChanged();
  }

  return (
    <div className="evolve" ref={group}>
      <Link href="/prompts" ref={link}>
        <span id={`${id}words`}>{state.words}</span>
        <span className="sr-only">, open Prompts</span>
      </Link>
      {state.kind === "running" && <span className="tag work">evolving</span>}
      {state.kind === "off" && (
        <button
          type="button"
          aria-disabled="true"
          aria-describedby={`${id}words`}
        >
          Evolve
        </button>
      )}
      {state.kind === "ready" && (
        <button
          type="button"
          ref={button}
          aria-expanded={open}
          aria-controls={open ? `${id}panel` : undefined}
          onClick={() => (open ? close() : setOpen(true))}
        >
          Evolve
        </button>
      )}
      {open && state.kind === "ready" && (
        <EvolvePanel
          id={`${id}panel`}
          r={r}
          busy={busy}
          error={error}
          onStart={press}
          onLeave={close}
        />
      )}
      <span className="sr-only" role="status">
        {said}
      </span>
    </div>
  );
}

/** The text of the last change of the state. */
function useAnnouncement(state: EvolveState): string {
  const [said, setSaid] = useState("");
  const before = useRef<EvolveState | null>(null);
  useEffect(() => {
    const text = announcement(before.current, state);
    before.current = state;
    if (text) setSaid(text);
  }, [state]);
  return said;
}
