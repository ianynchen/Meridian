import {
  type Answers,
  type Choice,
  FORMS,
  MISSED,
  NEEDS,
  needsNoMore,
  TYPES,
  typeLabel,
} from "../../lib/reviewQuality";

type Field = { key: keyof Answers; label: string; choices: Choice[] };

const MISSED_FIELDS: Field[] = [
  { key: "missed", label: "What it was", choices: MISSED },
];
const FIELDS: Field[] = [
  { key: "need", label: "What is needed", choices: NEEDS },
  {
    key: "document",
    label: "In which document",
    choices: TYPES.map((t) => ({ value: t, label: typeLabel(t) })),
  },
  { key: "form", label: "How it was raised", choices: FORMS },
];

/** The form "Your answer": the answers of a result, in place of the agent's. It holds no
 * state: `state` comes in, `onChange` carries the edits out. */
export function ChangeForm({
  state,
  busy,
  error,
  onChange,
  onFirst,
  onSubmit,
  onCancel,
}: {
  state: Answers;
  busy: boolean;
  error: string;
  onChange: (s: Answers) => void;
  /** Gets the first control, for the page to focus. */
  onFirst: (el: HTMLElement | null) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const fields =
    state.missed !== undefined
      ? MISSED_FIELDS
      : needsNoMore(state.need)
        ? FIELDS.slice(0, 1)
        : FIELDS;
  return (
    <form
      className="settings sys-form"
      aria-labelledby="change-h"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) onSubmit();
      }}
    >
      <h3 id="change-h">Your answer</h3>
      <div className="rows">
        {fields.map((f, i) => (
          <div key={f.key}>
            <label className="row-label" htmlFor={`change-${f.key}`}>
              {f.label}
            </label>
            <select
              id={`change-${f.key}`}
              ref={i === 0 ? onFirst : undefined}
              value={state[f.key]}
              onChange={(e) => onChange({ ...state, [f.key]: e.target.value })}
            >
              {f.choices.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        {/* aria-disabled while it runs: the focus stays here for a refusal. */}
        <button type="submit" aria-disabled={busy || undefined}>
          Change
        </button>{" "}
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
