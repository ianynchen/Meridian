import type { Group, Row } from "../../lib/unpinned";

/** The groups of the view, each under its heading and count; `row` draws one row. An empty
 * list says the transition is over. */
export function UnpinnedGroups({
  groups,
  row,
}: {
  groups: Group[];
  row: (r: Row) => React.ReactNode;
}) {
  if (groups.length === 0)
    return (
      <p className="lead">
        Each decision says what it applies to. The transition is over.
      </p>
    );
  return (
    <>
      {groups.map((g) => (
        <section key={g.key} aria-label={g.heading}>
          <h2>
            {g.heading} <span className="sys-meta">{g.count}</span>
          </h2>
          <ul className="projects">{g.rows.map(row)}</ul>
        </section>
      ))}
    </>
  );
}
