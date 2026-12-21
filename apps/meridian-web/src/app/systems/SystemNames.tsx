import { Fragment } from "react";

type Ref = { id: string; name: string; state: "confirmed" | "planned" };

/** System names, joined with ", "; `planned` after the name of a planned system. */
export function SystemNames({ systems }: { systems: readonly Ref[] }) {
  return systems.map((s, i) => (
    <Fragment key={s.id}>
      {i > 0 && ", "}
      {s.name}
      {s.state === "planned" && (
        <>
          {" "}
          <span className="sys-meta">planned</span>
        </>
      )}
    </Fragment>
  ));
}
