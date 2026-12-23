import type { components } from "@/lib/generated/api";
import type { Domain } from "../../lib/domains";
import type { Statement } from "../../lib/revision";
import { StatementFields } from "./StatementFields";

type Scope = components["schemas"]["ScopeEntryOut"];

/** The form "New decision". It holds no state: `state` comes in, `onChange` carries the edits
 * out. `stop` is why Record is off, or null. */
export function NewDecisionForm({
  state,
  scopes,
  domains,
  stop,
  busy,
  error,
  onChange,
  onFirst,
  onSubmit,
  onCancel,
}: {
  state: Statement;
  scopes: Scope[];
  domains: Domain[];
  stop: string | null;
  busy: boolean;
  error: string;
  onChange: (s: Statement) => void;
  /** Gets the first text, for the page to focus. */
  onFirst: (el: HTMLElement | null) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  return (
    <form
      className="settings sys-form"
      aria-label="New decision"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && !stop) onSubmit();
      }}
    >
      <div className="rows">
        <StatementFields
          id="new"
          state={state}
          scopes={scopes}
          domains={domains}
          busy={busy}
          onChange={(patch) => onChange({ ...state, ...patch })}
          onFirst={onFirst}
        />
      </div>
      {stop && (
        <p className="hint" id="new-stop">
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
          aria-describedby={stop ? "new-stop" : undefined}
        >
          Record
        </button>{" "}
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
