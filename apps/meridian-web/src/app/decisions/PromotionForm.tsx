import Link from "next/link";
import type { Domain } from "@/lib/domains";
import type { components } from "@/lib/generated/api";
import {
  type FormState,
  problem,
  type RelationKind,
} from "../../lib/promotion";

type Waiting = components["schemas"]["WaitingOut"];
type Scope = components["schemas"]["ScopeEntryOut"];
type Target = components["schemas"]["RelationTargetOut"];

const RELATIONS: { value: RelationKind; label: string; side: string }[] = [
  { value: "new", label: "New", side: "" },
  {
    value: "replaces",
    label: "Replaces",
    side: "The decision that it replaces",
  },
  {
    value: "partially_replaces",
    label: "Partially replaces",
    side: "The decision that it partly replaces",
  },
  {
    value: "supplements",
    label: "Supplements",
    side: "The decision that it supplements",
  },
];

const names = (list: Scope[]) => list.map((s) => s.name).join(", ");

/** The promotion form under a row: Applies to, Domain, Relation; then Promote, Decline (with
 * its reason) and Cancel. It holds no state: `state` and `reason` come in, `onChange` and
 * `onReason` carry the edits out. `targets` is null while it is read. */
export function PromotionForm({
  w,
  domains,
  scopes,
  targets,
  state,
  reason,
  busy,
  error,
  onChange,
  onReason,
  onPromote,
  onDecline,
  onCancel,
}: {
  w: Waiting;
  domains: Domain[];
  scopes: Scope[];
  targets: Target[] | null;
  state: FormState;
  reason: string;
  busy: boolean;
  error: string;
  onChange: (s: FormState) => void;
  onReason: (text: string) => void;
  onPromote: () => void;
  onDecline: () => void;
  onCancel: () => void;
}) {
  const id = `promote-${w.decision_id}`;
  const stop = problem(state);
  const relation = RELATIONS.find((r) => r.value === state.relation);
  const target = targets?.find((t) => t.decision_id === state.target);
  const mine = scopes.filter((s) => state.applies.includes(s.id));
  const set = (patch: Partial<FormState>) => onChange({ ...state, ...patch });
  return (
    <form
      className="settings sys-form"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        onPromote();
      }}
    >
      <h3 id={`${id}-h`}>Promote this decision</h3>
      <div className="rows">
        <div>
          <span className="row-label" id={`${id}-applies`}>
            Applies to
          </span>
          <div>
            {scopes.length === 0 ? (
              <p className="sys-meta">No systems or modules yet.</p>
            ) : (
              <fieldset className="opts" aria-labelledby={`${id}-applies`}>
                {scopes.map((s) => (
                  <label key={s.id}>
                    <input
                      type="checkbox"
                      checked={state.applies.includes(s.id)}
                      onChange={(e) =>
                        set({
                          applies: e.target.checked
                            ? [...state.applies, s.id]
                            : state.applies.filter((x) => x !== s.id),
                        })
                      }
                    />{" "}
                    {s.name} <span className="sys-meta">{s.kind}</span>
                  </label>
                ))}
              </fieldset>
            )}
          </div>
        </div>
        <div>
          <label className="row-label" htmlFor={`${id}-domain`}>
            Domain
          </label>
          {w.domain_open ? (
            <p>
              Waits for the domain <code>{w.proposed_domain}</code>.{" "}
              <Link href="/decisions/domains">Open Domains</Link>
            </p>
          ) : (
            <select
              id={`${id}-domain`}
              value={state.domain}
              onChange={(e) => set({ domain: e.target.value })}
            >
              {domains.map((d) => (
                <option key={d.name} value={d.name}>
                  {d.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div>
          <span className="row-label" id={`${id}-relation`}>
            Relation
          </span>
          <div>
            <fieldset className="opts" aria-labelledby={`${id}-relation`}>
              {RELATIONS.map((r) => (
                <label key={r.value}>
                  <input
                    type="radio"
                    name={`${id}-relation`}
                    checked={state.relation === r.value}
                    onChange={() => set({ relation: r.value })}
                  />{" "}
                  {r.label}
                </label>
              ))}
            </fieldset>
            {relation?.side && (
              <>
                {targets === null ? (
                  <p className="sys-meta">Reading the decisions…</p>
                ) : targets.length === 0 ? (
                  <p className="sys-meta">No decision to relate to.</p>
                ) : (
                  <p>
                    <label>
                      <span className="sr-only">
                        Decision that it relates to
                      </span>
                      <select
                        value={state.target ?? ""}
                        onChange={(e) =>
                          set({ target: e.target.value || null })
                        }
                      >
                        <option value="">Select a decision…</option>
                        {targets.map((t) => (
                          <option key={t.decision_id} value={t.decision_id}>
                            {t.outcome}
                          </option>
                        ))}
                      </select>
                    </label>
                  </p>
                )}
                {state.relation === "partially_replaces" && (
                  <p>
                    <label>
                      Which part
                      <input
                        className="wide"
                        value={state.part}
                        onChange={(e) => set({ part: e.target.value })}
                      />
                    </label>
                  </p>
                )}
                {target && (
                  <dl className="cmp">
                    <div>
                      <dt>This decision</dt>
                      <dd>{w.outcome}</dd>
                      <dd className="sys-meta">applies to {names(mine)}</dd>
                    </div>
                    <div>
                      <dt>{relation.side}</dt>
                      <dd>{target.outcome}</dd>
                      <dd className="sys-meta">
                        applies to {names(target.applies)}
                      </dd>
                    </div>
                  </dl>
                )}
              </>
            )}
          </div>
        </div>
        <div>
          <label className="row-label" htmlFor={`${id}-reason`}>
            Reason for declining
          </label>
          <input
            id={`${id}-reason`}
            className="wide"
            value={reason}
            onChange={(e) => onReason(e.target.value)}
          />
        </div>
      </div>
      {stop && !w.domain_open && (
        <p className="hint" id={`${id}-stop`}>
          {stop}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button
          type="submit"
          disabled={busy || w.domain_open || stop !== null}
          aria-describedby={stop ? `${id}-stop` : undefined}
        >
          Promote<span className="sr-only"> {w.outcome}</span>
        </button>{" "}
        <button
          type="button"
          disabled={busy || reason.trim() === ""}
          title={reason.trim() === "" ? "Write a reason first." : undefined}
          onClick={onDecline}
        >
          Decline<span className="sr-only"> {w.outcome}</span>
        </button>{" "}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
