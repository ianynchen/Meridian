"use client";

import type { components } from "@/lib/generated/api";
import { confirmLines } from "@/lib/systems";
import { Ask } from "./Ask";

type Detail = components["schemas"]["SystemDetailOut"];

/** A reason with each short commit in the monospace face (a reason names a commit once). */
function WithCommits({ text }: { text: string }) {
  return text
    .split(/\b([0-9a-f]{7})\b/)
    .map((part, i) => (i % 2 ? <code key={part}>{part}</code> : part));
}

/** The confirmation of a scan, in the page as the work queue's: the repos to scan with
 * their reasons, and each repo that stays as it is. */
export function ScanConfirm({
  detail,
  busy,
  error,
  onScan,
  onCancel,
}: {
  detail: Detail;
  busy: boolean;
  error: string;
  onScan: () => void;
  onCancel: () => void;
}) {
  const { title, repos, unchanged } = confirmLines(detail);
  return (
    <Ask
      title={title}
      act="Scan now"
      busy={busy}
      error={error}
      onAct={onScan}
      onCancel={onCancel}
    >
      <p>
        Sextant builds and reads each repo. One repo takes some minutes; they
        run one after the other.
      </p>
      <ul>
        {repos.map((r) => (
          <li key={r.url}>
            <strong>{r.url}</strong>: <WithCommits text={r.reason} />
          </li>
        ))}
      </ul>
      {unchanged && <p className="sys-meta">{unchanged}</p>}
    </Ask>
  );
}
