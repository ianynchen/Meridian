import type { WorkOrder } from "@/lib/workOrder";

type Break = NonNullable<WorkOrder["breaks"]>[number];

const RESULT: Record<NonNullable<Break["result"]>, [string, string]> = {
  found: ["ok", "found"],
  not_found: ["you", "not found"],
  not_tried: ["none", "not tried"],
};

/** The breaks of an integration run with what its tests gave; nothing for a component run. */
export function Breaks({ breaks }: { breaks: WorkOrder["breaks"] }) {
  if (!breaks?.length) return null;
  return (
    <>
      <h2>Breaks that the tests must find</h2>
      <p>
        Meridian makes each of these changes in the code and runs the test of
        its scenario. A good test then fails: it found the break.
      </p>
      <ul className="wo-findings">
        {breaks.map((b) => {
          const [kind, text] = b.result
            ? RESULT[b.result]
            : ["none", "no result yet"];
          return (
            <li key={b.scenario} className="wo-finding">
              <p className="wo-fhead">
                <strong>{b.scenario}</strong>
                <span className={`tag ${kind}`}>{text}</span>
              </p>
              <p className="wo-where">{b.path}</p>
              <p>{b.why}</p>
              <details className="wo-run">
                <summary>The change</summary>
                <dl>
                  <dt>Before</dt>
                  <dd>
                    <pre className="wo-quote">{b.old}</pre>
                  </dd>
                  <dt>After</dt>
                  <dd>
                    <pre className="wo-quote">{b.new}</pre>
                  </dd>
                </dl>
              </details>
            </li>
          );
        })}
      </ul>
    </>
  );
}
