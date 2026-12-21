import type { ReactNode } from "react";
import { Tag } from "./projects/parts";

/** A part of the product that Meridian does not have yet: its name and what it will hold.
 * It invents no data. `children` (a view line) go under the head. */
export function NotBuilt({
  title,
  will,
  children,
}: {
  title: string;
  will: string;
  children?: ReactNode;
}) {
  return (
    <main>
      <div className="head">
        <h1>{title}</h1>
        <Tag kind="nb">not built yet</Tag>
      </div>
      {children}
      <p className="lead">{will}</p>
    </main>
  );
}
