"use client";

import { useId, useReducer, useState } from "react";
import type { components } from "@/lib/generated/api";
import type { createApi } from "@/lib/generated/client";
import {
  CHOICE_START,
  callChoices,
  canAccept,
  choiceReducer,
  choiceReply,
} from "../../../lib/items";
// Relative: the node tests (vitest) do not resolve the `@/` alias.
import { questionParts } from "../../../lib/whatNeedsYou";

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
  const [{ picked, other, text }, choose] = useReducer(
    choiceReducer,
    CHOICE_START,
  );
  const [suggest, setSuggest] = useState(true);
  // The answers that the item offers (the explain session lists them), as radio buttons.
  // Code decides the form: check boxes only for the list "The agent's calls", where the
  // owner can name more than one. The last choice is "Other:" with a text box, which is
  // enabled only while "Other:" is selected (owner, 2026-12-01).
  const multiple = item.item_class === "agent-calls";
  // The calls of a plan's list: one check box each; the owner keeps the selected ones.
  const calls = multiple ? callChoices(item.text) : [];
  const choices =
    calls.length > 0
      ? calls.map((c) => c.label)
      : (item.explanation?.choices ?? []);
  // The item shows two times on the page (the Items list and "Waiting on you"): each copy
  // needs its own radio group.
  const group = useId();
  const reply =
    calls.length > 0
      ? choiceReply([], [], other ? text : null) // the selected calls are kept, not sent
      : choices.length > 0
        ? choiceReply(choices, picked, other ? text : null)
        : text;
  const path = { params: { path: { item_id: item.id } } };
  const isComment = item.kind === "comment"; // never accepted
  const willSuggest = suggest && answerWhy === undefined;
  const empty = reply.trim() === "";
  // On a comment, an empty reply is fine when the agent suggests: the comment is the instruction.
  const nothing = empty && !(isComment && willSuggest);
  return (
    <>
      {canAccept(item) && calls.length === 0 && (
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
          {choices.length > 0 ? (
            <fieldset className="choices">
              <legend>{multiple ? "Choose one or more" : "Choose one"}</legend>
              {multiple && (
                <p>
                  <button
                    type="button"
                    onClick={() => choose({ type: "all", choices })}
                  >
                    Select all
                  </button>{" "}
                  <button
                    type="button"
                    onClick={() => choose({ type: "clear" })}
                  >
                    Clear
                  </button>
                </p>
              )}
              {choices.map((choice) => (
                <label key={choice}>
                  <input
                    type={multiple ? "checkbox" : "radio"}
                    name={group}
                    checked={picked.includes(choice)}
                    onChange={() => choose({ type: "pick", choice, multiple })}
                  />{" "}
                  {choice}
                </label>
              ))}
              <label>
                <input
                  type={multiple ? "checkbox" : "radio"}
                  name={group}
                  checked={other}
                  onChange={(e) =>
                    // no focus jump: the arrow keys also select a radio button
                    choose({ type: "other", on: e.target.checked, multiple })
                  }
                />{" "}
                Other:
              </label>
              <textarea
                aria-label="Other"
                disabled={!other}
                value={text}
                onChange={(e) =>
                  choose({ type: "text", text: e.target.value, free: false })
                }
                rows={3}
              />
            </fieldset>
          ) : (
            <label>
              Reply
              <textarea
                value={text}
                onChange={(e) =>
                  choose({ type: "text", text: e.target.value, free: true })
                }
                rows={3}
              />
            </label>
          )}
          {calls.length > 0 && (
            <p>
              <button
                type="button"
                disabled={busy || picked.length === 0}
                title={
                  picked.length === 0
                    ? "Select the calls to keep first."
                    : undefined
                }
                onClick={() =>
                  void act(async () => {
                    if (!empty) {
                      const sent = await api.POST("/items/{item_id}/reply", {
                        ...path,
                        body: { body: reply },
                      });
                      if (sent.error) return sent;
                      // saved: a keep that fails must not send it a second time
                      choose({ type: "replied" });
                    }
                    const kept = await api.POST("/items/{item_id}/accept", {
                      ...path,
                      body: {
                        calls: calls
                          .filter((c) => picked.includes(c.label))
                          .map((c) => c.n),
                      },
                    });
                    if (!kept.error) choose({ type: "sent" });
                    return kept;
                  })
                }
              >
                Keep the selected calls
              </button>
            </p>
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
                ? calls.length > 0
                  ? 'Write in "Other:" first. To keep calls, use the other button.'
                  : choices.length > 0 && !other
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
                  // On a list of calls the ticks stay: "Keep the selected calls" reads them.
                  choose({ type: calls.length > 0 ? "replied" : "sent" });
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
/** The text of an item, in its parts (owner, 2026-12-01): the question, then the proposed
 * call and where the answer is kept, when the executor pass wrote them. The calls of a
 * plan's list are not repeated here: its check boxes show them. */
export function ItemText({
  item,
}: {
  item: Pick<Item, "text" | "item_class" | "state">;
}) {
  const { question, call, home } = questionParts(item.text);
  // Only while the list is open, and only the lines that became check boxes: a closed
  // list has no check boxes, so its text is the record of its calls.
  const boxed =
    item.item_class === "agent-calls" && item.state === "open"
      ? new Set(callChoices(item.text).map((c) => c.n))
      : new Set<number>();
  const shown =
    boxed.size > 0
      ? question
          .split("\n")
          .filter((line) => !boxed.has(Number(/^(\d+)\. /.exec(line)?.[1])))
          .join("\n")
          .trim()
      : question;
  return (
    <>
      <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {shown}
      </p>
      {(call || home) && (
        <dl className="fields">
          {call && (
            <div>
              <dt>Proposed call</dt>
              <dd>{call}</dd>
            </div>
          )}
          {home && (
            <div>
              <dt>The answer is kept in</dt>
              <dd>{home === "design" ? "the low-level TDD" : "this plan"}</dd>
            </div>
          )}
        </dl>
      )}
    </>
  );
}

/** One line of "Waiting on you" as a fold (owner-brief §3.6): open, it shows the item's
 * text in its parts, the reply and accept controls, and then its explanation, folded. The
 * page opens the first blocking question (`openAtStart`): the owner must see what to answer,
 * and the document must stay near the top. It has no
 * `item-<id>` anchor, so the link to the item still goes to the Items list. */
export function WaitingFold({
  line,
  openAtStart = false,
  ...actions
}: Actions & { line: string; openAtStart?: boolean }) {
  const { item } = actions;
  const [open, setOpen] = useState(openAtStart);
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {item.severity ?? item.kind}: {line}
      </summary>
      <ItemText item={item} />
      <div>
        <ReplyAccept {...actions} />
      </div>
      {item.explanation && (
        <details>
          <summary>Explanation</summary>
          <ExplanationParts explanation={item.explanation} />
        </details>
      )}
      <p>
        <a href={`#item-${item.id}`}>Show it in the Items list</a>
      </p>
    </details>
  );
}
