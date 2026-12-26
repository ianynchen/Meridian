"use client";

import { useRef, useState } from "react";
import { approveText, oneAtATime, refuseText } from "../../lib/promptsApi";
import { Ask } from "../systems/Ask";
import { improvementChanged } from "../useWatched";
import { RefuseForm } from "./RefuseForm";

/** The two answers of the owner to a new text: "Approve" asks one time, "Refuse" needs a reason. */
export function Offer({
  id,
  error,
  onError,
  onDecided,
}: {
  id: string;
  /** Why the last press was refused. */
  error: string;
  onError: (error: string) => void;
  onDecided: () => void;
}) {
  const [open, setOpen] = useState<"approve" | "refuse" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const approve = useRef<HTMLButtonElement>(null);
  const refuse = useRef<HTMLButtonElement>(null);

  const [decide] = useState(() =>
    oneAtATime((why: string | null) =>
      why === null ? approveText(id) : refuseText(id, why),
    ),
  );

  /** `why`: the reason of a refusal; null: approved. */
  async function send(why: string | null) {
    setBusy(true);
    onError("");
    const refused = await decide(why);
    setBusy(false);
    onError(refused);
    improvementChanged(); // also after a refusal: another tab was first
    if (!refused) onDecided();
  }

  function ask(which: "approve" | "refuse") {
    onError("");
    setOpen(which);
  }

  function cancel() {
    const opener = open === "approve" ? approve : refuse;
    setOpen(null);
    onError("");
    setTimeout(() => opener.current?.focus());
  }

  if (open === "approve")
    return (
      <Ask
        title="Approve the new text?"
        act="Approve"
        busy={busy}
        holdsFocus
        error={error}
        onAct={() => send(null)}
        onCancel={cancel}
      >
        <p>The next review uses this text.</p>
      </Ask>
    );
  if (open === "refuse")
    return (
      <RefuseForm
        reason={reason}
        busy={busy}
        error={error}
        onReason={setReason}
        onRefuse={() => send(reason)}
        onCancel={cancel}
      />
    );
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <div className="answers">
        <button
          type="button"
          className="solid"
          ref={approve}
          onClick={() => ask("approve")}
        >
          Approve
        </button>
        <button type="button" ref={refuse} onClick={() => ask("refuse")}>
          Refuse
        </button>
      </div>
    </>
  );
}
