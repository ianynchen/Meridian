import Link from "next/link";
import type { components } from "@/lib/generated/api";
import { type Choice, isEverything, toggled } from "../../lib/applies";

type Scope = components["schemas"]["ScopeEntryOut"];

/** The field "Applies to": a checkbox for Everything, one for each selectable system and
 * module (off while Everything is selected), and a disabled one for each module that waits for
 * confirmation, with one hint. It holds no state: `choice` comes in, `onChoice` carries the
 * edit out. `id` prefixes its element ids. */
export function AppliesTo({
  id,
  scopes,
  unconfirmed,
  choice,
  onChoice,
  onFirst,
}: {
  id: string;
  scopes: Scope[];
  unconfirmed: Scope[];
  choice: Choice;
  onChoice: (c: Choice) => void;
  /** Gets the first checkbox, for the page to focus. */
  onFirst: (el: HTMLElement | null) => void;
}) {
  const entries = [
    ...scopes.filter(isEverything),
    ...scopes.filter((s) => !isEverything(s)),
  ];
  const all = entries.some(
    (s) => isEverything(s) && choice.applies.includes(s.id),
  );
  return (
    <div>
      <span className="row-label" id={`${id}-applies`}>
        Applies to
      </span>
      <div>
        <fieldset className="opts" aria-labelledby={`${id}-applies`}>
          {entries.map((s, i) => (
            <label key={s.id}>
              <input
                type="checkbox"
                ref={i === 0 ? onFirst : undefined}
                disabled={all && !isEverything(s)}
                checked={choice.applies.includes(s.id)}
                onChange={(e) =>
                  onChoice(toggled(choice, scopes, s.id, e.target.checked))
                }
              />{" "}
              {isEverything(s) ? (
                "Everything"
              ) : (
                <>
                  {s.name} <span className="sys-meta">{s.kind}</span>
                </>
              )}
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
        {entries.every(isEverything) && (
          <p className="sys-meta">
            No systems or modules yet. Add one in{" "}
            <Link href="/systems">Systems</Link>.
          </p>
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
