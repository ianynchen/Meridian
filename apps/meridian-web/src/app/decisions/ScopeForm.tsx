import type { components } from "@/lib/generated/api";
import { scopeProblem } from "../../lib/scopeChange";
import { AppliesTo } from "./AppliesTo";

type Scope = components["schemas"]["ScopeEntryOut"];

/** The form "Change what it applies to": the field Applies to, checked with the decision's
 * scope. It holds no state: `selected` comes in, `onToggle` carries the edit out; Change
 * is off while nothing is selected or the set is the one it has. */
export function ScopeForm({
  scopes,
  current,
  selected,
  busy,
  error,
  onToggle,
  onFirst,
  onChange,
  onCancel,
}: {
  scopes: Scope[];
  /** The ids of the scope the decision has now. */
  current: string[];
  selected: string[];
  busy: boolean;
  error: string;
  onToggle: (scopeId: string, on: boolean) => void;
  onFirst: (el: HTMLElement | null) => void;
  onChange: () => void;
  onCancel: () => void;
}) {
  const stop = scopeProblem(selected, current);
  return (
    <form
      className="settings sys-form"
      aria-labelledby="scope-h"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && !stop) onChange();
      }}
    >
      <h3 id="scope-h">Change what it applies to</h3>
      <div className="rows">
        <AppliesTo
          id="scope"
          scopes={scopes}
          unconfirmed={[]}
          selected={selected}
          onToggle={onToggle}
          onFirst={onFirst}
        />
      </div>
      <p className="hint">
        Meridian records a new decision with the same text. It replaces this
        one.
      </p>
      {stop && (
        <p className="hint" id="scope-stop">
          {stop}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button
          type="submit"
          disabled={busy || stop !== null}
          aria-describedby={stop ? "scope-stop" : undefined}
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
