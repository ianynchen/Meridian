import { useEffect, useId, useRef } from "react";
import { skipLine, startText } from "@/lib/development";
import type { DevView } from "./Development";

type Start = DevView["starts"][number];

/** The id of a press's button: the question takes its place, so the button that comes back for the
 * focus is a new element. */
export const pressId = (checkId: string, press: "again" | "skip") =>
  `start-${press}-${checkId}`;

/** The start checks of a TDD: one line for each repo. A red one waits on the owner: its output in
 * a fold and its two presses. `asked`: the check whose "Continue without the check" question is
 * open. `off`: another box is open. */
export function StartChecks({
  view,
  asked,
  busy,
  off,
  onAgain,
  onAsk,
  onSkip,
  onCancel,
}: {
  view: DevView | null;
  asked: string | null;
  busy: boolean;
  off: boolean;
  onAgain: (checkId: string) => void;
  onAsk: (checkId: string) => void;
  onSkip: (checkId: string) => void;
  onCancel: () => void;
}) {
  const starts = view?.starts ?? [];
  const lines = starts.map((s) => startText(s, !!view?.paused));
  return (
    <>
      {/* always there, so a screen reader announces a line that comes or changes */}
      <p role="status" className="sr-only">
        {/* a reason can end with a full stop */}
        {lines.map((l) => l.replace(/\.$/, "")).join(". ")}
      </p>
      {view && starts.length > 0 && (
        <ul className="start-checks" aria-label="Start checks">
          {starts.map((s, i) => (
            <li
              key={s.repo_id}
              className={s.state === "red" ? "red" : undefined}
            >
              <p>
                {lines[i]}
                {s.state === "red" && (
                  <>
                    {" "}
                    <span className="tag you">waits on you</span>
                  </>
                )}
              </p>
              {s.state === "red" && s.check_id && (
                <>
                  {s.output && (
                    <details>
                      <summary className="start-output">
                        Output<span className="sr-only"> of {s.repo}</span>
                      </summary>
                      <pre className="wo-quote">{s.output}</pre>
                    </details>
                  )}
                  {asked === s.check_id ? (
                    <SkipConfirm
                      start={s}
                      line={skipLine(view, s)}
                      busy={busy}
                      onSkip={onSkip}
                      onCancel={onCancel}
                    />
                  ) : (
                    <Presses
                      start={s}
                      checkId={s.check_id}
                      paused={view.paused}
                      off={busy || off}
                      onAgain={onAgain}
                      onAsk={onAsk}
                    />
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Presses({
  start,
  checkId,
  paused,
  off,
  onAgain,
  onAsk,
}: {
  start: Start;
  checkId: string;
  paused: boolean;
  off: boolean;
  onAgain: (checkId: string) => void;
  onAsk: (checkId: string) => void;
}) {
  const why = useId();
  return (
    <div className="tk-line">
      <button
        type="button"
        id={pressId(checkId, "again")}
        disabled={off || paused}
        aria-describedby={paused ? why : undefined}
        onClick={() => onAgain(checkId)}
      >
        Check again<span className="sr-only">: {start.repo}</span>
      </button>
      <button
        type="button"
        id={pressId(checkId, "skip")}
        disabled={off}
        onClick={() => onAsk(checkId)}
      >
        Continue without the check
        <span className="sr-only">: {start.repo}</span>
      </button>
      {paused && <p id={why}>To check again, resume development first.</p>}
    </div>
  );
}

/** The question, in the place of the buttons. Escape cancels. */
function SkipConfirm({
  start,
  line,
  busy,
  onSkip,
  onCancel,
}: {
  start: Start;
  line: string;
  busy: boolean;
  onSkip: (checkId: string) => void;
  onCancel: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section
      className="queue-box"
      aria-labelledby={id}
      onKeyDown={(e) => {
        if (e.key === "Escape") onCancel();
      }}
    >
      <h3 id={id} ref={heading} tabIndex={-1}>
        Continue without the check of {start.repo}?
      </h3>
      <p>{line}</p>
      <button
        type="button"
        disabled={busy}
        onClick={() => onSkip(start.check_id as string)}
      >
        Continue without the check
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </section>
  );
}
