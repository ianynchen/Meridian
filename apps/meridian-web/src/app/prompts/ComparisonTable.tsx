import {
  type ComparedRow,
  comparisonOf,
  type Improvement,
} from "../../lib/improvement";
import { None } from "./None";

const USE = {
  check: ["For the check", "not used to write the new text"],
  learn: ["For learning", "only their known defects count"],
} as const;

/** One number with the current text, then with the new one. */
const Pair = ({ of: [now, next] }: { of: [string, string] }) => (
  <>
    <span className="sr-only">current text </span>
    {now}
    <span aria-hidden="true"> → </span>
    <span className="sr-only">, new text </span>
    <strong>{next}</strong>
  </>
);

const Group = ({ name, about }: { name: string; about: string }) => (
  <tr className="wave">
    <th scope="rowgroup" colSpan={5}>
      {name} <span>{about}</span>
    </th>
  </tr>
);

const Row = ({ row }: { row: ComparedRow }) => (
  <tr>
    <th scope="row">{row.name}</th>
    <td data-label="Bad findings">
      <Pair of={row.bad} />
    </td>
    <td data-label="Known defects found">
      {row.known > 0 ? (
        <>
          <Pair of={row.defects} /> <span className="of">of {row.known}</span>
        </>
      ) : (
        <None said="no known defects" />
      )}
    </td>
    <td data-label="Findings">
      <Pair of={row.findings} />
    </td>
    <td data-label="Score">
      <Pair of={row.score} />
    </td>
  </tr>
);

/** The numbers of the final check: both texts side by side, for each document and in total. */
export function ComparisonTable({
  checked,
}: {
  checked: Improvement["report"]["checked"];
}) {
  const { groups, total } = comparisonOf(checked);
  return (
    <>
      <p className="lead">
        The average of one review: current text → new text. Each text reviewed
        each document {checked[0].old.runs} times.
      </p>
      <table className="queue-waves quality">
        <caption className="sr-only">
          The current text and the new text, for each document
        </caption>
        <thead>
          <tr>
            <th scope="col">Document</th>
            <th scope="col">Bad findings</th>
            <th scope="col">Known defects found</th>
            <th scope="col">Findings</th>
            <th scope="col">Score</th>
          </tr>
        </thead>
        {groups.map(({ use, rows }) => (
          <tbody key={use}>
            <Group name={USE[use][0]} about={USE[use][1]} />
            {rows.map((row) => (
              <Row key={row.name} row={row} />
            ))}
          </tbody>
        ))}
        <tbody className="total">
          <Group
            name="What the result counts"
            about="the known defects of all documents, all else of the check documents"
          />
          <Row row={total} />
        </tbody>
      </table>
    </>
  );
}
