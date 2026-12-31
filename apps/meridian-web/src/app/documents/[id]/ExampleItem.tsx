"use client";

import { useId, useReducer, useState } from "react";
import type { components } from "@/lib/generated/api";
// Relative: the node tests (vitest) do not resolve the `@/` alias.
import {
  CHOICE_START,
  type ChoiceAction,
  type ChoiceState,
  choiceReducer,
  choiceReply,
} from "../../../lib/items";
import { ChoiceFields } from "./ChoiceFields";
import type { Act, Api } from "./ItemParts";

type Item = components["schemas"]["ItemOut"];
type Example = components["schemas"]["ExampleOut"];

type Actions = {
  item: Item;
  api: Api;
  act: Act;
  busy: boolean;
  // Why nothing can change the text now (a run works, an edit is open); undefined when it can.
  answerWhy?: string;
  // "Correct" or "Not useful" closed the example: the page keeps it in view.
  onAnswered: (itemId: string) => void;
};

const OUT_OF_DATE = "The text changed after this example. Press Review.";

/** A surprising example (MERIDIAN-295): the text, the case with its result, and the owner's
 * three answers in place of the reply box. The Items list and "Waiting on you" use the same
 * one. Nothing for an item that is no example. */
export function ExampleItem(actions: Actions) {
  const { item } = actions;
  const { example } = item;
  if (!example) return null;
  return (
    <div className="example">
      <p>
        Example · <span className="id">{example.requirement}</span>
      </p>
      <p>
        <q>{example.quote}</q>
      </p>
      <dl className="fields">
        <div>
          <dt>Given</dt>
          <dd>{example.given}</dd>
        </div>
        <div>
          <dt>When</dt>
          <dd>{example.when}</dd>
        </div>
        <div>
          <dt>Then</dt>
          <dd>{example.then}</dd>
        </div>
      </dl>
      <p>Why look at it: {example.why}</p>
      {item.replies.slice(1).map((r, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: replies are append-only text
        <p key={i}>Reply: {r}</p>
      ))}
      {item.state === "open" ? (
        <ExampleAnswers {...actions} example={example} />
      ) : (
        <p>
          {item.state}
          {item.reason && <> — {item.reason}</>}
        </p>
      )}
    </div>
  );
}

/** The state of the form: the choice and the reason. */
function ExampleAnswers(props: Actions & { example: Example }) {
  const [state, choose] = useReducer(choiceReducer, CHOICE_START);
  const [reason, setReason] = useState("");
  // The item shows two times on the page: each copy needs its own radio group and ids.
  const ids = useId();
  return (
    <ExampleForm
      {...props}
      state={state}
      choose={choose}
      reason={reason}
      setReason={setReason}
      ids={ids}
    />
  );
}

/** The three answers: "Correct", "Change it" and "Not useful". */
export function ExampleForm({
  item,
  example,
  api,
  act,
  busy,
  answerWhy,
  state,
  choose,
  reason,
  setReason,
  ids,
  onAnswered,
}: Actions & {
  example: Example;
  state: ChoiceState;
  choose: (action: ChoiceAction) => void;
  reason: string;
  setReason: (reason: string) => void;
  ids: string;
}) {
  const path = { params: { path: { item_id: item.id } } };
  // Why the two answers that change the text are off. `answerWhy` is first: Review is off too.
  const why = answerWhy ?? (example.current ? undefined : OUT_OF_DATE);
  const whyId = why ? `${ids}-why` : undefined;
  const reply = choiceReply(
    [example.proposal],
    state.picked,
    state.other ? state.text : null,
  );
  const noReason = reason.trim() === "";
  return (
    <>
      {why && <p id={whyId}>{why}</p>}
      <p className="question">Is this what you want?</p>
      <button
        type="button"
        disabled={busy || why !== undefined}
        title={why}
        aria-describedby={whyId}
        onClick={() =>
          void act(
            () => api.POST("/items/{item_id}/accept", path),
            () => onAnswered(item.id),
          )
        }
      >
        Correct
      </button>
      <ChoiceFields
        legend="Or change it:"
        choices={[example.proposal]}
        disabled={!example.current}
        group={ids}
        state={state}
        choose={choose}
      />
      <button
        type="button"
        disabled={busy || why !== undefined || reply === ""}
        title={
          why ??
          (reply !== ""
            ? undefined
            : state.other
              ? "Write the other rule first."
              : "Choose an answer first.")
        }
        aria-describedby={whyId}
        onClick={() =>
          void act(async () => {
            // The choice stays when the run does not start. The saved reply is then the last
            // one of the item, so the next press does not send it again.
            if (item.replies.at(-1) !== reply) {
              const sent = await api.POST("/items/{item_id}/reply", {
                ...path,
                body: { body: reply },
              });
              if (sent.error) return sent;
            }
            const started = await api.POST("/items/{item_id}/suggest", path);
            if (!started.error) choose({ type: "sent" });
            return started;
          })
        }
      >
        Change it
      </button>
      <label>
        Reason why it is not useful
        <input value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button
        type="button"
        disabled={busy || noReason}
        title={
          busy ? answerWhy : noReason ? "Write a reason first." : undefined
        }
        onClick={() =>
          void act(
            () =>
              api.POST("/items/{item_id}/reject", {
                ...path,
                body: { reason, fix_in_child: false },
              }),
            () => {
              setReason("");
              onAnswered(item.id);
            },
          )
        }
      >
        Not useful
      </button>
    </>
  );
}
