import type { Domain } from "@/lib/domains";

/** The registered domains: name, definition, number of decisions, and the edit of the
 * definition (a name is permanent). Below 48rem each row goes down as a block. */
export function DomainTable({
  domains,
  busy,
  onEdit,
}: {
  domains: Domain[];
  busy: boolean;
  onEdit: (d: Domain, from: HTMLElement) => void;
}) {
  return (
    <table className="queue-waves domains">
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Definition</th>
          <th scope="col">Decisions</th>
          <th scope="col">
            <span className="sr-only">Change</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {domains.map((d) => (
          <tr key={d.name}>
            <th scope="row">
              <code>{d.name}</code>
              {!d.active && (
                <>
                  {" "}
                  <span className="sys-meta">not active</span>
                </>
              )}
            </th>
            <td data-label="Definition">{d.definition}</td>
            <td data-label="Decisions">{d.decisions}</td>
            <td className="moves">
              <button
                type="button"
                className="small"
                disabled={busy}
                onClick={(e) => onEdit(d, e.currentTarget)}
              >
                Edit the definition<span className="sr-only"> of {d.name}</span>
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
