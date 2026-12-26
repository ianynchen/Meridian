import {
  decisionText,
  type Improvement,
  outcomeText,
  reasonsOf,
} from "../../lib/improvement";
import { reviewedAt } from "../../lib/systemReview";
import { ComparisonTable } from "./ComparisonTable";
import { TextDifference } from "./TextDifference";
import { TriedTexts } from "./TriedTexts";

/** One improvement: its state or result and the reasons, the decision of the owner, the numbers of both texts, the changed
 * text, and the texts tried. `children` comes after the reasons. */
export function ImprovementView({
  one,
  children,
}: {
  one: Improvement;
  children?: React.ReactNode;
}) {
  const { report, start_texts: before, best_texts: after } = one;
  const reasons = reasonsOf(one);
  const decision = decisionText(one);
  return (
    <>
      <p className="outcome">{outcomeText(one)}</p>
      {reasons.length > 0 && (
        <ul className="wo-reasons">
          {reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      {decision && <p className="decision">{decision}</p>}
      <dl className="wo-facts">
        <div>
          <dt>Started</dt>
          <dd>{reviewedAt(one.started_at)}</dd>
        </div>
        {one.ended_at && (
          <div>
            <dt>Ended</dt>
            <dd>{reviewedAt(one.ended_at)}</dd>
          </div>
        )}
        <div>
          <dt>Reviews done</dt>
          <dd>{report.reviews}</dd>
        </div>
      </dl>
      {children}
      {report.checked.length > 0 && (
        <>
          <h3>Current text and new text</h3>
          <ComparisonTable checked={report.checked} />
        </>
      )}
      {after && report.best !== 0 && (
        <>
          <h3>Changed text</h3>
          <TextDifference before={before} after={after} />
        </>
      )}
      <h3>Texts tried</h3>
      <TriedTexts tried={report.tried} best={report.best} />
    </>
  );
}
