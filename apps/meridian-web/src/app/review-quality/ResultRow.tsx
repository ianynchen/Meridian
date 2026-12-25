import Link from "next/link";
import { Fragment } from "react";
import { typeName } from "../../lib/readable";
import {
  agentText,
  answers,
  answerText,
  excerpt,
  itemHref,
  type Result,
} from "../../lib/reviewQuality";

export type Act = { label: string; run: (from: HTMLElement) => void };

/** What the agent said; the owner's answer comes first when there is one. */
function Answer({ r }: { r: Result }) {
  if (r.view === "not-asked") return null;
  if (r.view === "later-text")
    return (
      <p className="answer">Belongs in the {typeName(r.document ?? "")}.</p>
    );
  const now = answerText(answers(r));
  if (r.corrected === null) return <p className="answer">{now}</p>;
  if (now === agentText(r))
    return (
      <>
        <p className="answer">{now}</p>
        <p className="sys-meta">You agree with the agent.</p>
      </>
    );
  return (
    <>
      <p className="answer">You: {now}</p>
      <p className="sys-meta">Agent: {agentText(r)}</p>
    </>
  );
}

/** One result: the item as a link (or the question, or the text), the answer, the reason with
 * its quote, the document, and its acts. A form goes in `children`, under the row; a refusal
 * shows at the row. `touched` are the items that touch a part of a question that was not asked. */
export function ResultRow({
  r,
  touched,
  acts,
  off,
  error,
  children,
}: {
  r: Result;
  touched: Result[];
  acts: Act[];
  off: boolean;
  error: string;
  children?: React.ReactNode;
}) {
  const isQuote = r.view === "later-text";
  const name = r.note !== null ? excerpt(r.note) : isQuote ? r.quote : r.topic;
  return (
    <li>
      <div className="dec">
        <p className="what">
          {r.thread_id ? (
            <Link href={itemHref(r)}>{name}</Link>
          ) : isQuote ? (
            `“${name}”`
          ) : (
            name
          )}
        </p>
        <Answer r={r} />
        {r.reason && <p className="sys-meta">Reason: {r.reason}</p>}
        {r.quote && !isQuote && <p className="sys-meta">“{r.quote}”</p>}
        {touched.length > 0 && (
          <p className="sys-meta">
            Items that touch a part of it:{" "}
            {touched.map((t, i) => (
              <Fragment key={t.id}>
                {i > 0 && " · "}
                <Link href={itemHref(t)}>{excerpt(t.note ?? "")}</Link>
              </Fragment>
            ))}
          </p>
        )}
        <p className="sys-meta">
          From{" "}
          {r.thread_id ? r.title : <Link href={itemHref(r)}>{r.title}</Link>}
        </p>
        {error && <p role="alert">{error}</p>}
        <div className="acts">
          {acts.map((a) => (
            <button
              key={a.label}
              type="button"
              className="small"
              disabled={off}
              onClick={(e) => a.run(e.currentTarget)}
            >
              {a.label}
              <span className="sr-only">: {name}</span>
            </button>
          ))}
        </div>
      </div>
      {children}
    </li>
  );
}
