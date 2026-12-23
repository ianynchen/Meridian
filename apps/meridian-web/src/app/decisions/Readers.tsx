import { BOTH, type Choice, type Work } from "../../lib/applies";

const WORK: Record<Work, { label: string; runs: string }> = {
  design: { label: "Design", runs: "research, documents and their reviews" },
  code: { label: "Code", runs: "coding runs and code reviews" },
};

/** The field "Who reads it": a checkbox for each kind of work. It holds no state: `choice`
 * comes in, `onChoice` carries the edit out. `id` prefixes its element ids. */
export function Readers({
  id,
  choice,
  onChoice,
}: {
  id: string;
  choice: Choice;
  onChoice: (c: Choice) => void;
}) {
  return (
    <div>
      <span className="row-label" id={`${id}-readers`}>
        Who reads it
      </span>
      <div>
        <fieldset
          className="opts"
          aria-labelledby={`${id}-readers`}
          aria-describedby={`${id}-readers-hint`}
        >
          {BOTH.map((w) => (
            <label key={w}>
              <input
                type="checkbox"
                checked={choice.readers.includes(w)}
                onChange={(e) =>
                  onChoice({
                    ...choice,
                    readers: BOTH.filter((x) =>
                      x === w ? e.target.checked : choice.readers.includes(x),
                    ),
                  })
                }
              />{" "}
              {WORK[w].label} <span className="sys-meta">{WORK[w].runs}</span>
            </label>
          ))}
        </fieldset>
        <p className="hint" id={`${id}-readers-hint`}>
          Plans read both.
        </p>
      </div>
    </div>
  );
}
