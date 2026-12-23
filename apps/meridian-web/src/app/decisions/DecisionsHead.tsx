import Link from "next/link";
import type { Ref } from "react";

/** The head of "Waits on you" and of "All". */
export function DecisionsHead({
  title,
}: {
  /** The title, for a page that moves the focus to it. */
  title?: Ref<HTMLHeadingElement>;
}) {
  return (
    <div className="head">
      <h1 ref={title} tabIndex={-1}>
        Decisions
      </h1>
      <div className="act">
        <Link href="/decisions/new" className="button">
          New decision
        </Link>
      </div>
    </div>
  );
}
