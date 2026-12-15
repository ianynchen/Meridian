"use client";

import { useEffect, useId, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi } from "@/lib/generated/client";
import { mergeQuestion, press, type WorkOrder } from "@/lib/workOrder";

type Button = components["schemas"]["ButtonOut"];
type Answer = Promise<{ data?: WorkOrder; error?: unknown }>;
type Form = "note" | "close";

const FORM = {
  note: {
    opener: "Add a note",
    label: "What must change?",
    hint: "The agent fixes this in the same PR.",
    submit: "Add the note",
    going: "Adding the note…",
  },
  close: {
    opener: "Close the PR",
    label: "Why do you close it?",
    hint: "The ticket stays open. Close it when the work is merged in another PR: the next wave waits for it.",
    submit: "Close the PR",
    going: "Closing the PR…",
  },
};
const MOVED = "The PR changed after you opened this page. Read it again.";

/** The owner's presses on the PR (spec "The work order actions"): the Merge button for the page's
 * head, and the rest for under its facts. One panel is open at a time; a read of the page keeps it
 * and its text. `onView` takes the answer of a press, `reread` reads the page after a refusal.
 * `title` takes the focus when the pressed button is gone. */
export function useActions(
  v: WorkOrder,
  tddId: string,
  onView: (v: WorkOrder) => void,
  reread: () => Promise<void>,
) {
  // the question is about one head: a read with another one closes it
  const [open, setOpen] = useState<{ merge: string | null } | Form | null>(
    null,
  );
  const [text, setText] = useState("");
  const [going, setGoing] = useState<Form | "merge" | "retry" | null>(null);
  const [error, setError] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const merge = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const why = useId();

  // after the render that a press or a closed panel makes, the focus goes to the first of these
  // that is on the page and on (a timer could run before that render)
  const next = useRef<(HTMLElement | null)[]>([]);
  useEffect(() => {
    next.current
      .find((e) => e?.isConnected && !e.matches(":disabled"))
      ?.focus();
    next.current = [];
  });

  const { actions } = v;
  const asked = open !== null && typeof open === "object" ? open : null;
  const form = typeof open === "string" ? open : null;
  const question =
    asked && asked.merge === v.head_sha && actions.merge?.on
      ? mergeQuestion(v)
      : null;
  const stale = asked !== null && question === null;
  const moved = stale && asked.merge !== v.head_sha;
  useEffect(() => {
    if (!stale) return;
    // not Merge for a new head: the owner reads the page first
    next.current = moved ? [title.current] : [merge.current, title.current];
    setOpen(null);
    if (moved) setError(MOVED);
  }, [stale, moved]);

  function show(panel: typeof open, from: HTMLButtonElement) {
    opener.current = from;
    setOpen(panel);
  }
  function cancel() {
    next.current = [opener.current, title.current];
    setOpen(null);
    setText("");
    setError("");
  }
  async function send(
    kind: NonNullable<typeof going>,
    from: HTMLElement,
    call: () => Answer,
  ) {
    setGoing(kind);
    setError("");
    const r = await press(call, text);
    if (!r.view) await reread(); // the page may be old: the buttons follow the store
    next.current =
      r.error === MOVED
        ? [title.current]
        : [from, opener.current, title.current];
    if (r.view) {
      onView(r.view);
      setOpen(null);
    }
    setText(r.text);
    setError(r.error);
    setGoing(null);
  }

  const at = {
    params: { path: { document_id: tddId, work_order: v.work_order } },
  };
  const sendMerge = (from: HTMLElement, overrule: boolean) =>
    send("merge", from, () =>
      createApi().POST(
        "/documents/{document_id}/development/work/{work_order}/merge",
        { ...at, body: { sha: v.head_sha ?? "", overrule } },
      ),
    );
  const sendForm = (kind: Form, from: HTMLElement) =>
    send(kind, from, () =>
      kind === "note"
        ? createApi().POST(
            "/documents/{document_id}/development/work/{work_order}/note",
            { ...at, body: { text } },
          )
        : createApi().POST(
            "/documents/{document_id}/development/work/{work_order}/close",
            { ...at, body: { reason: text } },
          ),
    );
  const sendRetry = (from: HTMLElement) =>
    send("retry", from, () =>
      createApi().POST(
        "/documents/{document_id}/development/work/{work_order}/retry",
        at,
      ),
    );

  const off = going !== null || open !== null;
  const alert = error && <p role="alert">{error}</p>;
  const openerOf = (kind: Form, b: Button | null) =>
    b && (
      <>
        <button
          type="button"
          disabled={off || !b.on}
          aria-describedby={b.why ? `${why}${kind}` : undefined}
          onClick={(e) => show(kind, e.currentTarget)}
        >
          {FORM[kind].opener}
        </button>
        {b.why && (
          <span className="sys-meta" id={`${why}${kind}`}>
            {b.why}
          </span>
        )}
      </>
    );

  return {
    title,
    asking: question !== null, // the question lists the reasons of the verdict itself
    mergeButton: actions.merge && (
      <>
        {actions.merge.why && (
          <span className="sys-meta" id={why}>
            {actions.merge.why}
          </span>
        )}
        <button
          type="button"
          className="solid"
          ref={merge}
          disabled={off || !actions.merge.on}
          aria-describedby={actions.merge.why ? why : undefined}
          onClick={(e) =>
            mergeQuestion(v)
              ? show({ merge: v.head_sha }, e.currentTarget)
              : sendMerge(e.currentTarget, false)
          }
        >
          {going === "merge" && !question ? "Merging…" : "Merge"}
        </button>
      </>
    ),
    panels: (
      <>
        {question && (
          <Question
            {...question}
            busy={going !== null}
            onMerge={(from) => sendMerge(from, true)}
            onCancel={cancel}
          >
            {alert}
          </Question>
        )}
        {!question && !form && alert}
        {(actions.note || actions.close) && (
          <div className="wo-acts">
            {actions.retry && (
              <button
                type="button"
                disabled={off}
                onClick={(e) => sendRetry(e.currentTarget)}
              >
                {going === "retry" ? "Asking for a round…" : actions.retry}
              </button>
            )}
            {openerOf("note", actions.note)}
            {openerOf("close", actions.close)}
          </div>
        )}
        {form && (
          <WordsForm
            key={form}
            {...FORM[form]}
            text={text}
            busy={going !== null}
            onText={setText}
            onSend={(from) => sendForm(form, from)}
            onCancel={cancel}
          >
            {alert}
          </WordsForm>
        )}
      </>
    ),
  };
}

/** The question before a merge with open issues; its heading takes the focus, Escape cancels. */
function Question({
  title,
  reasons,
  body,
  busy,
  onMerge,
  onCancel,
  children,
}: {
  title: string;
  reasons: string[];
  body: string;
  busy: boolean;
  onMerge: (from: HTMLElement) => void;
  onCancel: () => void;
  children: React.ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => heading.current?.focus(), []);
  return (
    <section
      className="queue-box"
      aria-labelledby={id}
      onKeyDown={(e) => {
        if (e.key === "Escape" && !busy) onCancel();
      }}
    >
      <h3 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h3>
      <ul>
        {reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      <p>{body}</p>
      {children}
      <div className="wo-acts">
        <button
          type="button"
          className="solid"
          disabled={busy}
          onClick={(e) => onMerge(e.currentTarget)}
        >
          {busy ? "Merging…" : "Merge"}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}

/** The owner's words for a note or a close; the box takes the focus. No Escape: it would lose
 * the words. */
function WordsForm({
  opener,
  label,
  hint,
  submit,
  going,
  text,
  busy,
  onText,
  onSend,
  onCancel,
  children,
}: (typeof FORM)[Form] & {
  text: string;
  busy: boolean;
  onText: (t: string) => void;
  onSend: (from: HTMLElement) => void;
  onCancel: () => void;
  children: React.ReactNode;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => box.current?.focus(), []);
  return (
    <form
      className="queue-box"
      aria-label={opener}
      onSubmit={(e) => {
        e.preventDefault();
        if (button.current) onSend(button.current);
      }}
    >
      <label>
        {label}
        <textarea
          ref={box}
          required
          rows={4}
          value={text}
          readOnly={busy}
          aria-describedby={id}
          onChange={(e) => onText(e.target.value)}
        />
      </label>
      <p className="muted" id={id}>
        {hint}
      </p>
      {children}
      <div className="wo-acts">
        <button type="submit" ref={button} disabled={busy}>
          {busy ? going : submit}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
