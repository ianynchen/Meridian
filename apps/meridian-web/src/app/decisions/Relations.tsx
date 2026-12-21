import Link from "next/link";
import type { components } from "@/lib/generated/api";

type Relation = components["schemas"]["RelationOut"];

const NAMES: Record<Relation["name"], string> = {
  replaces: "Replaces",
  replaced_by: "Replaced by",
  replaces_in_part: "Replaces in part",
  replaced_in_part_by: "Replaced in part by",
  supplements: "Supplements",
  supplemented_by: "Supplemented by",
};

/** The class of a state tag: in force is ok; the rest is plain. */
export const stateTag = (state: string) =>
  state === "promoted" ? "tag ok" : "tag none";

/** The decisions that this one replaces, supplements or is replaced or supplemented by;
 * nothing at all when it has none. */
export function Relations({ relations }: { relations: Relation[] }) {
  if (relations.length === 0) return null;
  return (
    <section>
      <h2>Relations</h2>
      <table className="queue-waves">
        <thead>
          <tr>
            <th scope="col">Relation</th>
            <th scope="col">Decision</th>
            <th scope="col">Applies to</th>
            <th scope="col">State</th>
          </tr>
        </thead>
        <tbody>
          {relations.map((r) => (
            <tr key={`${r.name}-${r.decision_id}-${r.part ?? ""}`}>
              <th scope="row">
                {NAMES[r.name]}
                {r.part && <span className="sys-meta"> {r.part}</span>}
              </th>
              <td data-label="Decision">
                <Link href={`/decisions/${r.decision_id}`}>{r.outcome}</Link>
              </td>
              <td data-label="Applies to">
                {r.applies.length
                  ? r.applies.map((a) => a.name).join(", ")
                  : "not pinned"}
              </td>
              <td data-label="State">
                <span className={stateTag(r.state)}>{r.state}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
