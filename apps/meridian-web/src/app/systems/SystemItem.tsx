import Link from "next/link";
import type { components } from "@/lib/generated/api";
import { listTags, metaLine, plannedLine, shortDay } from "../../lib/systems";

type Overview = components["schemas"]["SystemOverviewOut"];

/** One system of the list: its name, its tags and its line of modules. A planned system
 * has the line of its TDD and its planned modules, and the Confirm button. */
export function SystemItem({
  s,
  busy,
  onConfirm,
}: {
  s: Overview;
  busy: boolean;
  onConfirm: () => void;
}) {
  const { system } = s;
  const by = system.planned_by;
  return (
    <li>
      <div>
        <Link href={`/systems/${system.id}`}>{system.name}</Link>
        {listTags(s).map((t) => (
          <span key={t.text} className={`tag ${t.kind}`}>
            {t.text}
          </span>
        ))}
        {system.state === "planned" && (
          <button
            type="button"
            className="small"
            disabled={busy}
            onClick={onConfirm}
          >
            Confirm<span className="sr-only"> {system.name}</span>
          </button>
        )}
      </div>
      <p className="sys-meta">
        {system.state === "planned" ? (
          <>
            {by && (
              <>
                From the TDD{" "}
                <Link href={`/documents/${by.id}`}>{by.title}</Link>, ratified{" "}
                {shortDay(system.created_at)}.{" "}
              </>
            )}
            {plannedLine(s.planned_modules)}
          </>
        ) : (
          metaLine(s)
        )}
      </p>
    </li>
  );
}
