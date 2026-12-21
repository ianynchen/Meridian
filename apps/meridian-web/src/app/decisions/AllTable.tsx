import Link from "next/link";
// relative: the tests run without the `@/` alias
import {
  choices,
  type Filter,
  filterRows,
  type Row,
} from "../../lib/decisionFilter";
import { shortDay } from "../../lib/systems";

/** The promoted decisions under three filters (domain, system, module). */
export function AllTable({
  rows,
  filter,
  onFilter,
}: {
  rows: Row[];
  filter: Filter;
  onFilter: (f: Filter) => void;
}) {
  const c = choices(rows);
  const shown = filterRows(rows, filter);
  const select = (label: string, key: keyof Filter, names: string[]) => (
    <label>
      {label}
      <select
        value={filter[key]}
        onChange={(e) => onFilter({ ...filter, [key]: e.target.value })}
      >
        <option value="">All</option>
        {names.map((n) => (
          <option key={n} value={n}>
            {n}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <>
      {rows.length > 0 && (
        <div className="filters">
          {select("Domain", "domain", c.domains)}
          {select("System", "system", c.systems)}
          {select("Module", "module", c.modules)}
        </div>
      )}
      {rows.length === 0 ? (
        <p className="lead">No decision is promoted yet.</p>
      ) : shown.length === 0 ? (
        <p className="lead">No decision matches.</p>
      ) : (
        <table className="queue-waves">
          <thead>
            <tr>
              <th scope="col">Decision</th>
              <th scope="col">Domain</th>
              <th scope="col">Applies to</th>
              <th scope="col">Promoted</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.decision_id}>
                <th scope="row">
                  <Link href={`/decisions/${r.decision_id}`}>{r.outcome}</Link>
                </th>
                <td data-label="Domain">{r.domain}</td>
                <td data-label="Applies to">
                  {r.applies.length
                    ? r.applies.map((a) => a.name).join(", ")
                    : "not pinned"}
                </td>
                <td data-label="Promoted">{shortDay(r.recorded_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
