"use client";

import { useState } from "react";
import type { components } from "@/lib/generated/api";
import type { createApi } from "@/lib/generated/client";
// Relative: the node tests (vitest) do not resolve the `@/` alias.
import { canAccept } from "../../../lib/items";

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
  // Why "Answer and suggest the edit" cannot start a run now; undefined when it can.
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
 * "Waiting on you" use the same one (owner-brief §3.6). A reopened item has no reply box. */
export function ReplyAccept({ item, api, act, busy, answerWhy }: Actions) {
  const [reply, setReply] = useState("");
  const path = { params: { path: { item_id: item.id } } };
  const isComment = item.kind === "comment"; // never accepted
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
          <label>
            Reply
            <input value={reply} onChange={(e) => setReply(e.target.value)} />
          </label>
          <button
            type="button"
            disabled={busy || reply.trim() === ""}
            title={reply.trim() === "" ? "Write a reply first." : undefined}
            onClick={() =>
              void act(
                () =>
                  api.POST("/items/{item_id}/reply", {
                    ...path,
                    body: { body: reply },
                  }),
                () => setReply(""),
              )
            }
          >
            Send reply
          </button>
          <button
            type="button"
            disabled={
              busy ||
              (reply.trim() === "" && !isComment) ||
              answerWhy !== undefined
            }
            title={
              answerWhy ??
              (reply.trim() === "" && !isComment
                ? "Write your answer first."
                : undefined)
            }
            onClick={() =>
              void act(async () => {
                // On a comment, an empty reply is fine: the comment is the instruction.
                if (reply.trim() !== "") {
                  const sent = await api.POST("/items/{item_id}/reply", {
                    ...path,
                    body: { body: reply },
                  });
                  if (sent.error) return sent;
                  // The reply is saved: clear it now, so a failed suggest cannot send it twice.
                  setReply("");
                }
                return api.POST("/items/{item_id}/suggest", path);
              })
            }
          >
            Answer and suggest the edit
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
