"use client";

import { useId } from "react";
import type { components } from "@/lib/generated/api";

type Check = components["schemas"]["ResearchCheckOut"];
export type Choice = components["schemas"]["ResearchChoiceIn"];

/** "a", "a and b", "a, b and c". */
function listed(words: string[]): string {
  return words.length < 2
    ? words.join("")
    : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

function title(check: Check): string {
  const pick = (verdict: string) =>
    listed(
      check.verdicts.filter((v) => v.verdict === verdict).map((v) => v.subject),
    );
  const [research, skip] = [pick("research"), pick("skip")];
  if (!skip) return `The agent suggests research on ${research}.`;
  if (!research) return `The agent suggests to skip ${skip}.`;
  return `The agent suggests research on ${research}, and to skip ${skip}.`;
}

/** The choice that Confirm sends, from the dialog's form: the ticked subjects and sources,
 * and the reason (blank: none). */
export function researchChoice(form: FormData): Choice {
  const reason = String(form.get("reason") ?? "").trim();
  return {
    subjects: form.getAll("subject").map(String),
    sources: form.getAll("source").map(String),
    reason: reason || null,
  };
}

/** The `assisted` research mode (research.md §19): the agent's verdicts, ticked as it
 * suggests; the owner changes them and confirms. `sources` are the source boxes; the check's
 * sources are ticked. */
export function ResearchDialog({
  check,
  sources,
  busy,
  onConfirm,
  onClose,
}: {
  check: Check;
  sources: string[];
  busy: boolean;
  onConfirm: (choice: Choice) => void;
  onClose: () => void;
}) {
  const heading = useId();
  return (
    <dialog open className="research-check" aria-labelledby={heading}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onConfirm(researchChoice(new FormData(e.currentTarget)));
        }}
      >
        <p id={heading}>{title(check)}</p>
        <fieldset disabled={busy}>
          <legend>The subjects to research</legend>
          {check.verdicts.map((v) => (
            <div key={v.subject}>
              <label>
                <input
                  type="checkbox"
                  name="subject"
                  aria-describedby={`${heading}-${v.subject}`}
                  value={v.subject}
                  defaultChecked={v.verdict === "research"}
                />{" "}
                {v.subject}
              </label>{" "}
              <span id={`${heading}-${v.subject}`}>
                — {v.verdict === "skip" ? `skip: ${v.reason}` : v.reason}
              </span>
            </div>
          ))}
          {check.always.map((subject) => (
            <div key={subject}>{subject} — always runs</div>
          ))}
        </fieldset>
        {sources.length > 0 && (
          <fieldset disabled={busy}>
            <legend>Research: the sources to read</legend>
            {sources.map((name) => (
              <label key={name}>
                <input
                  type="checkbox"
                  name="source"
                  value={name}
                  defaultChecked={check.sources.includes(name)}
                />{" "}
                {name}{" "}
              </label>
            ))}
          </fieldset>
        )}
        <label>
          Reason for a subject you skip against the agent's advice:{" "}
          <input name="reason" disabled={busy} />
        </label>
        <p>
          <button type="submit" disabled={busy}>
            Confirm
          </button>{" "}
          <button type="button" onClick={onClose}>
            Close
          </button>
        </p>
      </form>
    </dialog>
  );
}
