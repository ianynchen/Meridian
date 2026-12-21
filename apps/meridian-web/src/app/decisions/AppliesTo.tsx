import Link from "next/link";
import type { components } from "@/lib/generated/api";

type Scope = components["schemas"]["ScopeEntryOut"];

/** The field "Applies to": a checkbox for each selectable system and module, and a disabled
 * one for each module that waits for confirmation, with one hint. It holds no state:
 * `selected` comes in, `onToggle` carries the edit out. `id` prefixes its element ids. */
export function AppliesTo({
  id,
  scopes,
  unconfirmed,
  selected,
  onToggle,
  onFirst,
}: {
  id: string;
  scopes: Scope[];
  unconfirmed: Scope[];
  selected: string[];
  onToggle: (scopeId: string, on: boolean) => void;
  /** Gets the first checkbox, for the page to focus. */
  onFirst: (el: HTMLElement | null) => void;
}) {
  return (
    <div>
      <span className="row-label" id={`${id}-applies`}>
        Applies to
      </span>
      <div>
        {scopes.length === 0 && (
          <p className="sys-meta">
            No systems or modules yet. Add one in{" "}
            <Link href="/systems">Systems</Link>.
          </p>
        )}
        {(scopes.length > 0 || unconfirmed.length > 0) && (
          <fieldset className="opts" aria-labelledby={`${id}-applies`}>
            {scopes.map((s, i) => (
              <label key={s.id}>
                <input
                  type="checkbox"
                  ref={i === 0 ? onFirst : undefined}
                  checked={selected.includes(s.id)}
                  onChange={(e) => onToggle(s.id, e.target.checked)}
                />{" "}
                {s.name} <span className="sys-meta">{s.kind}</span>
              </label>
            ))}
            {unconfirmed.map((s) => (
              <label key={s.id}>
                <input
                  type="checkbox"
                  disabled
                  checked={false}
                  aria-describedby={`${id}-unconfirmed`}
                />{" "}
                {s.name} <span className="sys-meta">{s.kind}</span>
              </label>
            ))}
          </fieldset>
        )}
        {unconfirmed.length > 0 && (
          <p className="hint" id={`${id}-unconfirmed`}>
            Proposed, but not confirmed yet. Confirm it in{" "}
            <Link href="/systems/modules">Systems, Modules</Link>; then select
            it here.
          </p>
        )}
      </div>
    </div>
  );
}
