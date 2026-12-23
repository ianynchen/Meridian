import type { components } from "@/lib/generated/api";
import type { Domain } from "../../lib/domains";
import type { RevisionRelation, RevisionState } from "../../lib/revision";
import { AppliesTo } from "./AppliesTo";

type Scope = components["schemas"]["ScopeEntryOut"];

const RELATIONS: { value: RevisionRelation; label: string; hint: string }[] = [
  {
    value: "replaces",
    label: "Replaces",
    hint: "Meridian records a new decision. It replaces this one at once.",
  },
  {
    value: "partially_replaces",
    label: "Replaces a part",
    hint: "Meridian records a new decision. Write only what is new. The rest of this one stays in force.",
  },
  {
    value: "supplements",
    label: "Supplements",
    hint: "Meridian records a new decision. Write only what is new. This one stays in force.",
  },
];

const TEXTS = [
  { key: "outcome", label: "Decision" },
  { key: "scenario", label: "Context" },
  { key: "reasoning", label: "Reasoning" },
] as const;

/** The form "Change this decision": the relation first, because it fills or empties the three
 * texts; then the texts, Applies to and Domain. It holds no state: `state` comes in, `onChange`
 * and `onRelation` carry the edits out. `stop` is why Change is off, or null. */
export function ReviseForm({
  state,
  scopes,
  domains,
  stop,
  busy,
  error,
  onChange,
  onRelation,
  onFirst,
  onSubmit,
  onCancel,
}: {
  state: RevisionState;
  scopes: Scope[];
  domains: Domain[];
  stop: string | null;
  busy: boolean;
  error: string;
  onChange: (s: RevisionState) => void;
  onRelation: (relation: RevisionRelation) => void;
  /** Gets the first control, for the page to focus. */
  onFirst: (el: HTMLElement | null) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const set = (patch: Partial<RevisionState>) =>
    onChange({ ...state, ...patch });
  return (
    <form
      className="settings sys-form"
      aria-labelledby="revise-h"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && !stop) onSubmit();
      }}
    >
      <h3 id="revise-h">Change this decision</h3>
      <div className="rows">
        <div>
          <span className="row-label" id="revise-relation">
            Relation
          </span>
          <div>
            <fieldset className="opts" aria-labelledby="revise-relation">
              {RELATIONS.map((r, i) => (
                <label key={r.value}>
                  <input
                    type="radio"
                    name="revise-relation"
                    ref={i === 0 ? onFirst : undefined}
                    checked={state.relation === r.value}
                    onChange={() => onRelation(r.value)}
                  />{" "}
                  {r.label}
                </label>
              ))}
            </fieldset>
            {state.relation === "partially_replaces" && (
              <p>
                <label>
                  Which part
                  <input
                    className="wide"
                    readOnly={busy}
                    value={state.part}
                    onChange={(e) => set({ part: e.target.value })}
                  />
                </label>
              </p>
            )}
            <p className="hint">
              {RELATIONS.find((r) => r.value === state.relation)?.hint}
            </p>
          </div>
        </div>
        {TEXTS.map(({ key, label }) => (
          <div key={key}>
            <label className="row-label" htmlFor={`revise-${key}`}>
              {label}
            </label>
            <textarea
              id={`revise-${key}`}
              className="prose"
              required
              readOnly={busy}
              value={state[key]}
              onChange={(e) => set({ [key]: e.target.value })}
            />
          </div>
        ))}
        <AppliesTo
          id="revise"
          scopes={scopes}
          unconfirmed={[]}
          selected={state.applies}
          onToggle={(id, on) =>
            set({
              applies: on
                ? [...state.applies, id]
                : state.applies.filter((x) => x !== id),
            })
          }
          onFirst={() => {}}
        />
        <div>
          <label className="row-label" htmlFor="revise-domain">
            Domain
          </label>
          <select
            id="revise-domain"
            value={state.domain}
            onChange={(e) => set({ domain: e.target.value })}
          >
            {domains.map((d) => (
              <option key={d.name} value={d.name}>
                {d.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      {stop && (
        <p className="hint" id="revise-stop">
          {stop}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        {/* aria-disabled while it runs: the focus stays here for a refusal. */}
        <button
          type="submit"
          disabled={stop !== null}
          aria-disabled={busy || undefined}
          aria-describedby={stop ? "revise-stop" : undefined}
        >
          Change
        </button>{" "}
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
