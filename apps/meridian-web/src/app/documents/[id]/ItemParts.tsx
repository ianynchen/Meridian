"use client";

import { useId, useState } from "react";
import type { components } from "@/lib/generated/api";
import type { createApi } from "@/lib/generated/client";
// Relative: the node tests (vitest) do not resolve the `@/` alias.
import { canAccept, choiceReply } from "../../../lib/items";

type Item = components["schemas"]["ItemOut"];
type Explanation = components["schemas"]["ExplanationOut"];
export type Api = ReturnType<typeof createApi>;
export type Act = (
  call: () => Promise<{ error?: unknown }>,
  after?: () => void,
) => Promise<void>;

type Actions = {
  item: Item;
  api: Api;
  act: Act;
  busy: boolean;
  // Why "Suggest edit from this answer" cannot start a run now; undefined when it can.
  answerWhy?: string;
};

// The explain session's four parts under an item's text (readable-items §3.5).
export function ExplanationParts({
  explanation,
}: {
  explanation: Explanation;
}) {
  return (
    <dl>
      <dt>Background</dt>
      <dd>{explanation.background}</dd>
      <dt>In plain words</dt>
      <dd>{explanation.plain}</dd>
      <dt>The documents say</dt>
      <dd>
        {explanation.says.map((s, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the quotes never change order
          <p key={i}>
            {s.id && <>{s.id}: </>}
            <q>{s.quote}</q>
          </p>
        ))}
        {explanation.absent && <p>{explanation.absent}</p>}
      </dd>
      <dt>If it stays</dt>
      <dd>{explanation.effect}</dd>
    </dl>
  );
}

/** The Accept button and the reply box of an open item: the Items list and the fold of
 * "Waiting on you" use the same one (owner-brief §3.6). A reopened item has no reply box.
 * One Send button: it saves the reply and, with the check box on (the default), starts the
 * agent's run that suggests the edit from it. */
export function ReplyAccept({ item, api, act, busy, answerWhy }: Actions) {
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [suggest, setSuggest] = useState(true);
  // The answers that the item offers (the explain session lists them), as radio buttons.
  // Code decides the form: check boxes only for the list "The agent's calls", where the
  // owner can name more than one. "Other" opens the text box.
  const choices = item.explanation?.choices ?? [];
  const multiple = item.item_class === "agent-calls";
  const [otherPicked, setOther] = useState(false);
  // Text that the owner typed before the choices came (the explanation arrives after the
  // item) keeps "Other" on, so it stays in view.
  const other = otherPicked || (text !== "" && picked.length === 0);
  // The item shows two times on the page (the Items list and "Waiting on you"): each copy
  // needs its own radio group.
  const group = useId();
  const reply =
    choices.length > 0
      ? choiceReply(choices, picked, other ? text : null)
      : text;
  const setReply = (value: string) => {
    setText(value);
    if (value === "") {
      setPicked([]);
      setOther(false);
    }
  };
  const path = { params: { path: { item_id: item.id } } };
  const isComment = item.kind === "comment"; // never accepted
  const willSuggest = suggest && answerWhy === undefined;
  const empty = reply.trim() === "";
  // On a comment, an empty reply is fine when the agent suggests: the comment is the instruction.
  const nothing = empty && !(isComment && willSuggest);
  return (
    <>
      {canAccept(item) && (
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(() => api.POST("/items/{item_id}/accept", path))
          }
        >
          {item.reopened ? "Accept the point" : "Accept"}
        </button>
      )}
      {!item.reopened && (
        <>
          {choices.length > 0 && (
            <fieldset>
              <legend>{multiple ? "Choose one or more" : "Choose one"}</legend>
              {choices.map((choice) => (
                <label
                  key={choice}
                  style={{ display: "block", overflowWrap: "anywhere" }}
                >
                  <input
                    type={multiple ? "checkbox" : "radio"}
                    name={group}
                    checked={picked.includes(choice)}
                    onChange={(e) => {
                      if (!multiple) {
                        setPicked([choice]);
                        setOther(false);
                        setText("");
                      } else if (e.target.checked) {
                        setPicked([...picked, choice]);
                      } else {
                        setPicked(picked.filter((c) => c !== choice));
                      }
                    }}
                  />{" "}
                  {choice}
                </label>
              ))}
              <label style={{ display: "block" }}>
                <input
                  type={multiple ? "checkbox" : "radio"}
                  name={group}
                  checked={other}
                  onChange={(e) => {
                    setOther(e.target.checked);
                    if (!e.target.checked) setText("");
                    if (!multiple) setPicked([]);
                  }}
                />{" "}
                Other
              </label>
            </fieldset>
          )}
          {(choices.length === 0 || other) && (
            <label>
              {choices.length > 0 ? "Your answer" : "Reply"}
              <textarea
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={3}
              />
            </label>
          )}
          <label>
            <input
              type="checkbox"
              checked={willSuggest}
              disabled={answerWhy !== undefined}
              aria-describedby={answerWhy ? `why-${item.id}` : undefined}
              onChange={(e) => setSuggest(e.target.checked)}
            />
            Suggest edit from this answer
          </label>
          {answerWhy && <p id={`why-${item.id}`}>{answerWhy}</p>}
          <button
            type="button"
            disabled={busy || nothing}
            title={
              nothing
                ? choices.length > 0 && !other
                  ? "Choose an answer first."
                  : "Write a reply first."
                : undefined
            }
            onClick={() =>
              void act(async () => {
                let sent: { error?: unknown } = {};
                if (!empty) {
                  sent = await api.POST("/items/{item_id}/reply", {
                    ...path,
                    body: { body: reply },
                  });
                  if (sent.error) return sent;
                  // The reply is saved: clear it now, so a failed suggest cannot send it twice.
                  setReply("");
                }
                return willSuggest
                  ? api.POST("/items/{item_id}/suggest", path)
                  : sent;
              })
            }
          >
            Send
          </button>
        </>
      )}
    </>
  );
}

/** One line of "Waiting on you" as a fold (owner-brief §3.6): open, it shows the item's full
 * note, its explanation and the reply and accept controls. It has no `item-<id>` anchor, so the
 * link to the item still goes to the Items list. */
export function WaitingFold({ line, ...actions }: Actions & { line: string }) {
  const { item } = actions;
  return (
    <details>
      <summary>
        {item.severity ?? item.kind}: {line}
      </summary>
      <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {item.text}
      </p>
      {item.explanation && <ExplanationParts explanation={item.explanation} />}
      <div>
        <ReplyAccept {...actions} />
      </div>
      <p>
        <a href={`#item-${item.id}`}>Show it in the Items list</a>
      </p>
    </details>
  );
}
