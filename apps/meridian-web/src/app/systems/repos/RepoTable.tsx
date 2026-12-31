"use client";

import Link from "next/link";
import type { components } from "@/lib/generated/api";
import {
  checkLine,
  displayUrl,
  linkText,
  scanTime,
  startLine,
  stateTag,
} from "@/lib/systems";
import { Tag } from "../../projects/parts";

type Repo = components["schemas"]["RepoOut"];

const short = (commit: string) => commit.slice(0, 7);

/** The registered repos: each with its documents, its check command, main now, its last
 * good scan and its state. On a phone each repo goes down as a block, each value after its label. */
export function RepoTable({
  repos,
  busy,
  onEdit,
  onRemove,
  onCheck,
}: {
  repos: Repo[];
  busy: boolean;
  onEdit: (repo: Repo, from: HTMLElement) => void;
  onRemove: (repo: Repo, from: HTMLElement) => void;
  onCheck: (repo: Repo, from: HTMLElement) => void;
}) {
  return (
    <table className="repo-table">
      <colgroup>
        <col />
        <col className="c-main" />
        <col className="c-scan" />
        <col className="c-state" />
        <col className="c-acts" />
      </colgroup>
      <thead>
        <tr>
          <th scope="col">Repo</th>
          <th scope="col">Main now</th>
          <th scope="col">Last scan</th>
          <th scope="col">State</th>
          <th scope="col">
            <span className="sr-only">Change</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {repos.map((r) => {
          const tag = stateTag(r);
          const check = checkLine(r);
          const start = startLine(r);
          const notes = [r.nothing_read, r.install_error, r.enrich].filter(
            (n): n is string => n !== null,
          );
          return (
            <tr key={r.id}>
              <th scope="row">
                <span className="name">{r.name}</span>
                <span className="sub url">{displayUrl(r.url)}</span>
                <span className="sub">
                  {r.branch} · issues:{" "}
                  {r.issues_url ? (
                    <a href={r.issues_url}>{linkText(r.issues_url)}</a>
                  ) : (
                    "none"
                  )}
                </span>
                {r.documents.length > 0 && (
                  <ul className="docs">
                    {r.documents.map((d) => (
                      <li key={d.id}>
                        <Link href={`/systems/repos/${r.id}/documents/${d.id}`}>
                          {d.name}
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
                {r.documents_from && (
                  <span className="why">
                    These documents are from <code>{r.documents_from}</code>.
                  </span>
                )}
                {notes.map((n) => (
                  <span key={n} className="why">
                    {n}
                  </span>
                ))}
                <span className="check">
                  {check.command && <code>{check.command}</code>}
                  <Tag kind={check.tag.kind}>{check.tag.text}</Tag>
                </span>
                {check.tag.why && <span className="why">{check.tag.why}</span>}
                {check.other && (
                  <span className="why">
                    The last scan proposes: <code>{check.other}</code>
                  </span>
                )}
                {start.other && (
                  <span className="why">
                    The last scan proposes to start the app with:{" "}
                    <code>{start.other}</code>
                  </span>
                )}
              </th>
              <td data-label="Main now">
                {r.main_now ? <code>{short(r.main_now)}</code> : "unknown"}
              </td>
              <td data-label="Last scan">
                {r.last_ok?.commit ? (
                  <>
                    <code>{short(r.last_ok.commit)}</code>
                    <span className="sub">
                      Sextant {r.last_ok.sextant_version}
                      {r.last_ok.finished_at &&
                        ` · ${scanTime(r.last_ok.finished_at)}`}
                    </span>
                  </>
                ) : (
                  "none"
                )}
              </td>
              <td data-label="State">
                <Tag kind={tag.kind}>{tag.text}</Tag>
                {tag.why && <span className="why">{tag.why}</span>}
              </td>
              <td className="acts">
                <button
                  type="button"
                  className="small"
                  disabled={busy}
                  onClick={(e) => onEdit(r, e.currentTarget)}
                >
                  Edit<span className="sr-only"> {r.name}</span>
                </button>
                <button
                  type="button"
                  className="small"
                  disabled={busy}
                  onClick={(e) => onRemove(r, e.currentTarget)}
                >
                  Remove<span className="sr-only"> {r.name}</span>
                </button>
                <button
                  type="button"
                  className="small"
                  disabled={busy}
                  onClick={(e) => onCheck(r, e.currentTarget)}
                >
                  Check command<span className="sr-only"> of {r.name}</span>
                </button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
