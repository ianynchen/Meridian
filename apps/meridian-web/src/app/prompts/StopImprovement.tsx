"use client";

import { useRef, useState } from "react";
import { oneAtATime, stopImprovement } from "@/lib/promptsApi";
import { Ask } from "../systems/Ask";
import { improvementChanged } from "../useWatched";

/** The button "Stop" of the running improvement, and its question. */
export function StopImprovement({
  id,
  onStopped,
}: {
  id: string;
  onStopped: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stop] = useState(() => oneAtATime(() => stopImprovement(id)));
  const opener = useRef<HTMLButtonElement>(null);

  async function act() {
    setBusy(true);
    setError("");
    const refused = await stop();
    setBusy(false);
    setError(refused);
    improvementChanged(); // also after a refusal: it ended before
    if (!refused) onStopped();
  }

  if (asking)
    return (
      <Ask
        title="Stop the improvement?"
        act="Stop"
        busy={busy}
        holdsFocus
        error={error}
        onAct={act}
        onCancel={() => {
          setAsking(false);
          setError("");
          setTimeout(() => opener.current?.focus());
        }}
      >
        <p>
          The texts tried stay on this page. The next improvement starts from
          the current text again.
        </p>
      </Ask>
    );
  return (
    <p className="stop">
      <button type="button" ref={opener} onClick={() => setAsking(true)}>
        Stop
      </button>
    </p>
  );
}
