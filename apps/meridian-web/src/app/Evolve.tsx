"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type RefObject, useEffect, useId, useRef, useState } from "react";
import {
  announcement,
  changesByItself,
  type EvolveState,
  evolveState,
  type Readiness,
} from "@/lib/improvement";
import { oneAtATime, readReadiness, startImprovement } from "@/lib/promptsApi";
import { EvolvePanel } from "./EvolvePanel";
import { useDismiss } from "./useDismiss";
import { improvementChanged, useWatched } from "./useWatched";

/** What the header shows after a read; null: not known. Only the owner's decision ends an offer, so it
 * stays after a read that failed. */
export const shownState = (
  data: Readiness | undefined,
  error: string,
): Readiness | null => (data && (!error || data.offer) ? data : null);

/** The button "Evolve" of the site header. */
export function Evolve() {
  const { data, error } = useWatched(
    readReadiness,
    changesByItself,
    usePathname(),
  );
  return <EvolveGroup r={shownState(data, error)} />;
}

/** The words, which open the page "Prompts", and the button or the progress; or the link to a text that waits for the owner. `r` is null while the
 * state is not known: then only the status line is there, which still knows the state before. */
export function EvolveGroup({ r }: { r: Readiness | null }) {
  const state = r && evolveState(r);
  const group = useRef<HTMLDivElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
  const words = useId();
  const said = useAnnouncement(state);
  return (
    <div className="evolve" ref={group}>
      {state && (
        <Link
          href="/prompts"
          ref={link}
          className={state.kind === "offer" ? "you" : undefined}
        >
          <span id={words}>{state.words}</span>
          <span className="sr-only">, open Prompts</span>
        </Link>
      )}
      {state?.kind === "running" && <span className="tag work">evolving</span>}
      {state?.kind === "off" && (
        <button type="button" aria-disabled="true" aria-describedby={words}>
          Evolve
        </button>
      )}
      {r && state?.kind === "ready" && (
        <StartButton
          r={r}
          group={group}
          onStarted={() => link.current?.focus()} // the button leaves
        />
      )}
      <span className="sr-only" role="status">
        {said}
      </span>
    </div>
  );
}

/** The button that is on, with its panel. It is there only while a start is possible, so a panel
 * that was open does not come back later. */
function StartButton({
  r,
  group,
  onStarted,
}: {
  r: Readiness;
  /** A press outside of it closes the panel. */
  group: RefObject<HTMLElement | null>;
  onStarted: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [start] = useState(() => oneAtATime(startImprovement));
  const button = useRef<HTMLButtonElement>(null);
  const panel = useId();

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
    onStarted();
    improvementChanged();
  }

  return (
    <>
      <button
        type="button"
        ref={button}
        aria-expanded={open}
        aria-controls={open ? panel : undefined}
        onClick={() => (open ? close() : setOpen(true))}
      >
        Evolve
      </button>
      {open && (
        <EvolvePanel
          id={panel}
          r={r}
          busy={busy}
          error={error}
          onStart={press}
          onLeave={close}
        />
      )}
    </>
  );
}

/** The text of the last change of the state. A state that is not known is no change. */
function useAnnouncement(state: EvolveState | null): string {
  const [said, setSaid] = useState("");
  const before = useRef<EvolveState | null>(null);
  useEffect(() => {
    if (!state) return;
    const text = announcement(before.current, state);
    before.current = state;
    if (text) setSaid(text);
  }, [state]);
  return said;
}
