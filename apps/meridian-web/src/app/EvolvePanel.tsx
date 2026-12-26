import Link from "next/link";
import { useEffect, useId, useRef } from "react";
import { type Readiness, timeText } from "@/lib/improvement";

/** The question before a start: what it uses, what it costs, and "Start". Its heading takes the
 * focus when it opens. */
export function EvolvePanel({
  id,
  r,
  busy,
  error,
  onStart,
  onLeave,
}: {
  id: string;
  r: Readiness;
  /** The start is sent: the button is off and keeps the focus. */
  busy: boolean;
  /** Why the start was refused. */
  error: string;
  onStart: () => void;
  onLeave: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const title = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="evolve-panel" id={id} aria-labelledby={title}>
      <h2 id={title} ref={heading} tabIndex={-1}>
        Evolve the review prompt?
      </h2>
      <dl>
        <dt>New reviews</dt>
        <dd>
          {r.reviews}, with {r.bad} bad {r.bad === 1 ? "result" : "results"}
        </dd>
        <dt>Rounds</dt>
        <dd>{r.rounds}</dd>
        <dt>Time</dt>
        <dd>{timeText(r.rounds)}</dd>
      </dl>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button
          type="button"
          className="solid"
          aria-disabled={busy || undefined}
          onClick={onStart}
        >
          Start
        </button>
        <Link href="/settings#improvement" onClick={onLeave}>
          Change settings
        </Link>
      </div>
    </section>
  );
}
