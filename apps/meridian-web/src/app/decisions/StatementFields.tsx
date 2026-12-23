import Link from "next/link";
import type { components } from "@/lib/generated/api";
import type { Domain } from "../../lib/domains";
import type { Statement } from "../../lib/revision";
import { AppliesTo } from "./AppliesTo";
import { Readers } from "./Readers";

type Scope = components["schemas"]["ScopeEntryOut"];

const TEXTS = [
  { key: "outcome", label: "Decision" },
  { key: "scenario", label: "Context" },
  { key: "reasoning", label: "Reasoning" },
] as const;

/** The fields of what a decision says: the three texts, Applies to, Who reads it and Domain,
 * as rows of a form. It holds no state: `state` comes in, `onChange` carries what changed. `id`
 * prefixes its element ids. */
export function StatementFields({
  id,
  state,
  scopes,
  domains,
  busy,
  onChange,
  onFirst,
}: {
  id: string;
  state: Statement;
  scopes: Scope[];
  domains: Domain[];
  busy: boolean;
  onChange: (patch: Partial<Statement>) => void;
  /** Gets the first text, for a page to focus. */
  onFirst?: (el: HTMLElement | null) => void;
}) {
  return (
    <>
      {TEXTS.map(({ key, label }, i) => (
        <div key={key}>
          <label className="row-label" htmlFor={`${id}-${key}`}>
            {label}
          </label>
          <textarea
            id={`${id}-${key}`}
            className="prose"
            ref={i === 0 ? onFirst : undefined}
            required
            readOnly={busy}
            value={state[key]}
            onChange={(e) => onChange({ [key]: e.target.value })}
          />
        </div>
      ))}
      <AppliesTo
        id={id}
        scopes={scopes}
        unconfirmed={[]}
        choice={state}
        onChoice={onChange}
        onFirst={() => {}}
      />
      <Readers id={id} choice={state} onChoice={onChange} />
      {domains.length === 0 ? (
        <div>
          <span className="row-label">Domain</span>
          <p className="sys-meta">
            No domain is active yet. Approve one in{" "}
            <Link href="/decisions/domains">Domains</Link>.
          </p>
        </div>
      ) : (
        <div>
          <label className="row-label" htmlFor={`${id}-domain`}>
            Domain
          </label>
          <select
            id={`${id}-domain`}
            value={state.domain}
            onChange={(e) => onChange({ domain: e.target.value })}
          >
            {domains.map((d) => (
              <option key={d.name} value={d.name}>
                {d.name}
              </option>
            ))}
          </select>
        </div>
      )}
    </>
  );
}
