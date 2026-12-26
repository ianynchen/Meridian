"use client";

import { useEffect, useRef, useState } from "react";
import { chooseVersion, oneAtATime } from "../../lib/promptsApi";
import { improvementChanged } from "../useWatched";

/** An update of Meridian took the owner's version out of use. The owner can keep the file: then the
 * next improvement does not try the old text first. It asks nothing, because nothing in use changes. */
export function LeftNotice({
  running,
  onKept,
}: {
  running: boolean;
  /** The notice left the page after a press. */
  onKept: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [keep] = useState(() => oneAtATime(() => chooseVersion(null)));
  const kept = useRef(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when the notice leaves
  useEffect(
    () => () => {
      if (kept.current) onKept();
    },
    [],
  );

  async function press() {
    setBusy(true);
    setError("");
    const refused = await keep();
    setError(refused);
    if (refused) setBusy(false);
    else kept.current = true; // busy until the new data takes this away
    improvementChanged();
  }

  return (
    <div className="left">
      <p>
        Meridian was updated, so its own text is in use again.
        {!running && " The next improvement tries your text first."}
      </p>
      {error && <p role="alert">{error}</p>}
      <button
        type="button"
        aria-disabled={busy || undefined}
        onClick={() => {
          if (!busy) void press();
        }}
      >
        Keep Meridian’s text
      </button>
    </div>
  );
}
