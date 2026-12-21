"use client";

import Link from "next/link";
import type { components } from "@/lib/generated/api";
import { SystemNames } from "../SystemNames";

export type Member = components["schemas"]["MemberOut"];

/** The modules of one system: each a link to its row in the Modules view, its kind as
 * plain text, its repo, the other systems it is in, and Remove. On a phone each module goes
 * down as a block, each value after its label (the work queue's narrow form). */
export function Members({
  members,
  busy,
  onRemove,
}: {
  members: Member[];
  busy: boolean;
  onRemove: (member: Member, from: HTMLElement) => void;
}) {
  return (
    <table className="queue-waves">
      <thead>
        <tr>
          <th scope="col">Module</th>
          <th scope="col">Kind</th>
          <th scope="col">Repo</th>
          <th scope="col">Also in</th>
          <th scope="col">
            <span className="sr-only">Change</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {members.map((mb) => {
          const m = mb.module;
          return (
            <tr key={m.id}>
              <th scope="row">
                <Link href={`/systems/modules#module-${m.id}`}>{m.name}</Link>
                {m.key && m.key !== m.name && m.key !== "." && (
                  <>
                    {" "}
                    <span className="id">{m.key}</span>
                  </>
                )}
              </th>
              <td data-label="Kind">{m.kind ?? "not known"}</td>
              <td data-label="Repo">
                {mb.repo?.name ??
                  (m.planned_repo && (
                    <span className="sys-meta">{m.planned_repo} (new)</span>
                  ))}
              </td>
              <td data-label="Also in">
                <SystemNames systems={mb.also_in} />
              </td>
              <td className="moves">
                <button
                  type="button"
                  className="small"
                  disabled={busy}
                  onClick={(e) => onRemove(mb, e.currentTarget)}
                >
                  Remove<span className="sr-only"> {m.name}</span>
                </button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
