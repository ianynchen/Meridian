import { caseName, type Improvement } from "../../lib/improvement";

const Score = ({ value, none }: { value?: number | null; none: string }) =>
  value === undefined || value === null ? (
    <>
      <span aria-hidden="true">–</span>
      <span className="sr-only">{none}</span>
    </>
  ) : (
    value.toFixed(2)
  );

/** Each text that the improvement tried, with the reason of the agent and its scores. */
export function TriedTexts({
  tried,
  best,
}: Pick<Improvement["report"], "tried" | "best">) {
  const cases = [...new Set(tried.flatMap((t) => Object.keys(t.scores)))];
  return (
    <>
      <p className="lead">
        A score goes from 0 to 1. Useful findings make it higher; bad findings
        and missed defects make it lower.
      </p>
      <table className="queue-waves quality tried">
        <caption className="sr-only">
          The texts tried, with their scores
        </caption>
        <thead>
          <tr>
            <th scope="col">Text</th>
            {cases.map((c) => (
              <th key={c} scope="col">
                {caseName(c)}
              </th>
            ))}
            <th scope="col">Repeats, average</th>
          </tr>
        </thead>
        <tbody>
          {tried.map((text, n) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: texts are only added at the end
            <tr key={n}>
              <th scope="row">
                {n === 0 ? "Current text" : `New text ${n}`}
                {best === n && (
                  <>
                    {" "}
                    <span className="tag none">best</span>
                  </>
                )}
                {text.why && <span className="sys-meta">{text.why}</span>}
              </th>
              {cases.map((c) => (
                <td key={c} data-label={caseName(c)}>
                  <Score value={text.scores[c]} none="not reviewed yet" />
                </td>
              ))}
              <td data-label="Repeats, average">
                <Score value={text.repeated} none="not repeated" />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
