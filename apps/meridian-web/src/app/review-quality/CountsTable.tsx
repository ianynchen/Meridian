import type { Counts } from "../../lib/reviewQuality";

type Row = {
  id: string;
  name: string;
  /** A muted line under the name. */
  sub?: string;
  counts: Counts;
  /** In place of the bare number of useful items. */
  useful?: string;
  /** null: this row counts no misses; left out in each row: the table has no such column. */
  missed?: number | null;
};

/** The counts of the items, one row for each review or prompt. */
export function CountsTable({
  caption,
  first,
  rows,
}: {
  caption: string;
  first: string;
  rows: Row[];
}) {
  const misses = rows.some((r) => r.missed !== undefined);
  return (
    <table className="queue-waves quality">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr>
          <th scope="col">{first}</th>
          <th scope="col">Items</th>
          <th scope="col">Useful</th>
          <th scope="col">Wrong document</th>
          <th scope="col">Bad question</th>
          <th scope="col">Nothing needed</th>
          {misses && <th scope="col">Missed</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <th scope="row">
              {r.name}
              {r.sub && <span className="sys-meta">{r.sub}</span>}
            </th>
            <td data-label="Items">{r.counts.items}</td>
            <td data-label="Useful">{r.useful ?? r.counts.useful}</td>
            <td data-label="Wrong document">{r.counts.wrong_document}</td>
            <td data-label="Bad question">{r.counts.bad_question}</td>
            <td data-label="Nothing needed">{r.counts.nothing}</td>
            {misses && (
              <td data-label="Missed">
                {r.missed ?? (
                  <>
                    <span aria-hidden="true">–</span>
                    <span className="sr-only">not counted</span>
                  </>
                )}
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
