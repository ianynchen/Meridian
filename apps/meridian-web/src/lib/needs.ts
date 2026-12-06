import type { components } from "./generated/api";

export type Need = components["schemas"]["NeedOut"];

/** A piece of a work-order range as the page shows it: `text`, and the work order it
 * links to (`id`); a separator has no id. A shortened end ("04") has its full id as
 * `label`, the link's accessible name. */
export type RangePart = { text: string; id?: string; label?: string };

const NUMBERED = /^(.*?)(\d+)$/;

// Whether `b` is the work order after `a`: "WO-PRI5-01" then "WO-PRI5-02".
function follows(a: string, b: string): boolean {
  const [x, y] = [NUMBERED.exec(a), NUMBERED.exec(b)];
  return !!x && !!y && x[1] === y[1] && Number(y[2]) === Number(x[2]) + 1;
}

/** Work-order ids as links: a run of three or more as its first id "to" the last number
 * ("WO-PRI5-01 to 04"), each other id in full, with ", " between. */
export function workOrderParts(ids: string[]): RangePart[] {
  const runs: string[][] = [];
  for (const id of ids) {
    const run = runs.at(-1);
    if (run && follows(run[run.length - 1], id)) run.push(id);
    else runs.push([id]);
  }
  return runs
    .flatMap((run): RangePart[][] => {
      if (run.length < 3) return run.map((id) => [{ text: id, id }]);
      const last = run[run.length - 1];
      return [
        [
          { text: run[0], id: run[0] },
          { text: " to " },
          { text: NUMBERED.exec(last)?.[2] ?? last, id: last, label: last },
        ],
      ];
    })
    .flatMap((group, i) => (i ? [{ text: ", " }, ...group] : group));
}

/** `workOrderParts` as one line of text. */
export function workOrderRange(ids: string[]): string {
  return workOrderParts(ids)
    .map((p) => p.text)
    .join("");
}

/** Operations under their contract, in the given order:
 * "CON-PRI-05: append_part, compute_gaps; CON-PRI-04: convert". */
export function operationsText(operations: string[]): string {
  const byContract = new Map<string, string[]>();
  for (const op of operations) {
    const dot = op.lastIndexOf(".");
    const contract = op.slice(0, dot);
    byContract.set(contract, [
      ...(byContract.get(contract) ?? []),
      op.slice(dot + 1),
    ]);
  }
  return [...byContract]
    .map(([contract, names]) => `${contract}: ${names.join(", ")}`)
    .join("; ");
}

/** A need as one line: the component (its operations when the provider is not known),
 * then the gap words, or its work orders. */
export function needLine(n: Need): string {
  const who = n.component ? n.component_name : operationsText(n.operations);
  return `${who} — ${n.gap ?? workOrderRange(n.work_orders)}`;
}
