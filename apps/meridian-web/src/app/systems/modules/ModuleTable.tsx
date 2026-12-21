"use client";

import Link from "next/link";
import type { components } from "@/lib/generated/api";
// relative: the tests run without the `@/` alias
import { displayUrl, scanTime } from "../../../lib/systems";
import { SystemNames } from "../SystemNames";

type Group = components["schemas"]["RepoModulesOut"];
export type ModuleView = components["schemas"]["ModuleViewOut"];
export type Act = ModuleView["acts"][number];

const ACT_TEXT: Record<Act, string> = {
  give_repo: "Give the repo",
  edit: "Edit",
  confirm: "Confirm",
  ignore: "Not a module",
  link: "Link",
  retire: "Retire",
};

/** The modules of each repo, under a header row with the repo's URL and its last scan. The
 * API gives each kind's reason, tag and acts; on a phone each module goes down as a block,
 * each value after its label (the work queue's narrow form). */
export function ModuleTable({
  groups,
  busy,
  onAct,
}: {
  groups: Group[];
  busy: boolean;
  onAct: (act: Act, view: ModuleView, from: HTMLElement) => void;
}) {
  return (
    <table className="queue-waves">
      <thead>
        <tr>
          <th scope="col">Module</th>
          <th scope="col">Kind</th>
          <th scope="col">In systems</th>
          <th scope="col">State</th>
          <th scope="col">
            <span className="sr-only">Change</span>
          </th>
        </tr>
      </thead>
      {groups.map((g) => (
        <tbody key={g.repo?.id ?? "no-repo"}>
          <tr className="wave">
            <th colSpan={5} scope="colgroup">
              {g.repo ? g.repo.name : "No repo yet"}{" "}
              <span>
                {g.repo ? (
                  <>
                    {displayUrl(g.repo.url)} ·{" "}
                    {g.scanned_at ? (
                      <>
                        scanned {scanTime(g.scanned_at)}
                        {g.commit && (
                          <>
                            {" "}
                            at <code>{g.commit.slice(0, 7)}</code>
                          </>
                        )}
                      </>
                    ) : (
                      "never scanned"
                    )}
                  </>
                ) : (
                  "planned by a design"
                )}
              </span>
            </th>
          </tr>
          {g.modules.map((v) => {
            const m = v.module;
            return (
              <tr key={m.id} id={`module-${m.id}`}>
                <th scope="row">
                  {m.name}
                  {m.key && m.key !== m.name && m.key !== "." && (
                    <>
                      {" "}
                      <span className="id">{m.key}</span>
                    </>
                  )}
                  {m.path && m.path !== m.name && (
                    <span className="sys-meta">{m.path}</span>
                  )}
                  {m.planned_repo && !m.repo_id && (
                    <span className="sys-meta">{m.planned_repo} (new)</span>
                  )}
                </th>
                <td data-label="Kind">
                  {m.kind}
                  {m.kind_source === "person" && (
                    <>
                      {" "}
                      <span className="tag moved">set by you</span>
                    </>
                  )}
                  {v.kind_why && <span className="sys-meta">{v.kind_why}</span>}
                </td>
                <td data-label="In systems">
                  <SystemNames
                    systems={
                      // a plan row is in no system yet: the planned system it came with
                      v.systems.length === 0 &&
                      m.planned_by &&
                      v.proposed_system
                        ? [v.proposed_system]
                        : v.systems
                    }
                  />
                </td>
                <td data-label="State">
                  <span className={`tag ${v.tag.kind}`}>{v.tag.text}</span>
                  {m.planned_by ? (
                    <span className="sys-meta">
                      From the TDD{" "}
                      <Link href={`/documents/${m.planned_by.id}`}>
                        {m.planned_by.title}
                      </Link>
                      .
                    </span>
                  ) : (
                    v.tag.why && <span className="sys-meta">{v.tag.why}</span>
                  )}
                </td>
                <td className="moves">
                  {v.acts.map((a) => (
                    <button
                      key={a}
                      type="button"
                      className="small"
                      disabled={busy}
                      onClick={(e) => onAct(a, v, e.currentTarget)}
                    >
                      {ACT_TEXT[a]}
                      <span className="sr-only"> {m.name}</span>
                    </button>
                  ))}
                </td>
              </tr>
            );
          })}
        </tbody>
      ))}
    </table>
  );
}
