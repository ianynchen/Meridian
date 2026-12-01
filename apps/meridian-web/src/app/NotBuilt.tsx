import { Tag } from "./projects/parts";

/** A part of the product that Meridian does not have yet: its name and what it will hold.
 * It invents no data. */
export function NotBuilt({ title, will }: { title: string; will: string }) {
  return (
    <main>
      <div className="head">
        <h1>{title}</h1>
        <Tag kind="nb">not built yet</Tag>
      </div>
      <p className="lead">{will}</p>
    </main>
  );
}
