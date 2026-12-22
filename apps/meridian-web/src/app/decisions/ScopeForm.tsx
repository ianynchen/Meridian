import type { components } from "@/lib/generated/api";
import type { Domain } from "../../lib/domains";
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
  domains,
  domain = "",
  onDomain,
  heading = "Change what it applies to",
  submit = "Change",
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
  /** The domains to choose from; with them the form shows the field Domain. */
  domains?: Domain[];
  domain?: string;
  onDomain?: (name: string) => void;
  /** The head and the submit button; Change by default. */
  heading?: string;
  submit?: string;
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
      <h3 id="scope-h">{heading}</h3>
      <div className="rows">
        <AppliesTo
          id="scope"
          scopes={scopes}
          unconfirmed={[]}
          selected={selected}
          onToggle={onToggle}
          onFirst={onFirst}
        />
        {domains && (
          <div>
            <label className="row-label" htmlFor="scope-domain">
              Domain
            </label>
            <select
              id="scope-domain"
              value={domain}
              onChange={(e) => onDomain?.(e.target.value)}
            >
              {domains.map((d) => (
                <option key={d.name} value={d.name}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
        )}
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
          {submit}
        </button>{" "}
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
