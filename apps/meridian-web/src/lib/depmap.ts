/** The dependency map of the Plans page (spec "The Plans page"): one column for each build
 * step, a box for each component, an arrow from a component to each component that needs it.
 * Pure geometry in px, so code keeps the step columns (mermaid's layout cannot). */

export type Box = { id: string; x: number; y: number; w: number; h: number };
export type Arrow = { from: string; to: string; d: string; cycle: boolean };

export const BOX_W = 208;
export const BOX_H = 68;
const GAP_X = 28;
const GAP_Y = 28;
// Between two arrow ends on one side of a box, and between two arrows in one row gap.
const PORT = 12;
const LANE = 5;
// How far an arrow between two boxes of one column bends out to their right.
const LOOP = 28;

/** The boxes and arrows of the map. Columns are the steps in order, then one last column
 * for the components with no step (a cycle, or one that needs a cycle); a column keeps the
 * given order. `edges` are [needer, needed]; each arrow runs from the needed box to the
 * needer box, and `cycle` is true for an edge of one of `cycles` (each member needs the
 * next, the last needs the first). An arrow ends at its own point on each box, and one
 * that passes a column runs in the gap between two rows, so no box hides it. */
export function layout(
  components: { id: string; step: number | null }[],
  edges: [string, string][],
  cycles: string[][],
): {
  boxes: Box[];
  arrows: Arrow[];
  columns: { step: number | null; x: number }[];
  width: number;
  height: number;
} {
  const steps = [...new Set(components.map((c) => c.step))].sort(
    (a, b) => (a ?? Number.POSITIVE_INFINITY) - (b ?? Number.POSITIVE_INFINITY),
  );
  const columns = steps.map((step, i) => ({ step, x: i * (BOX_W + GAP_X) }));
  const rows = new Map<number | null, number>();
  const boxes = components.map((c) => {
    const row = rows.get(c.step) ?? 0;
    rows.set(c.step, row + 1);
    const x = columns[steps.indexOf(c.step)].x;
    return { id: c.id, x, y: row * (BOX_H + GAP_Y), w: BOX_W, h: BOX_H };
  });
  const most = Math.max(0, ...rows.values());
  const at = new Map(boxes.map((b) => [b.id, b]));
  const inCycle = new Set(
    cycles.flatMap((c) => c.map((id, i) => `${id} ${c[(i + 1) % c.length]}`)),
  );
  const pairs = edges.flatMap(([needer, needed]) => {
    const s = at.get(needed);
    const t = at.get(needer);
    return s && t ? [{ needer, needed, s, t }] : [];
  });
  // The end of an arrow on one side of a box: the arrows of that side spread around its
  // middle, in the order of the boxes at their other end, so they do not cross there.
  const port = (box: Box, side: "out" | "in", other: Box) => {
    const all = pairs
      .filter((p) => p.t.x > p.s.x && (side === "out" ? p.s : p.t) === box)
      .map((p) => (side === "out" ? p.t : p.s))
      .sort((a, b) => a.y - b.y || a.x - b.x);
    const i = all.indexOf(other);
    const y = box.y + box.h / 2 + (i - (all.length - 1) / 2) * PORT;
    return Math.min(Math.max(y, box.y + 6), box.y + box.h - 6);
  };
  const lanes = new Map<number, number>();
  let looped = false;
  let bottom = false;
  const arrows = pairs.map(({ needer, needed, s, t }) => {
    let d: string;
    if (t.x > s.x) {
      const x1 = s.x + s.w;
      const y1 = port(s, "out", t);
      const y2 = port(t, "in", s);
      const bend = GAP_X / 2;
      if (t.x - x1 === GAP_X) {
        d = `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${t.x - bend} ${y2}, ${t.x} ${y2}`;
      } else {
        // Past a column: into the row gap nearest the two ends, along it, then out.
        const k = Math.min(
          Math.max(Math.round((y1 + y2) / 2 / (BOX_H + GAP_Y)), 1),
          most,
        );
        if (k === most) bottom = true;
        const n = lanes.get(k) ?? 0;
        lanes.set(k, n + 1);
        const off = ((n % 5) % 2 ? 1 : -1) * Math.ceil((n % 5) / 2) * LANE;
        const yc = k * (BOX_H + GAP_Y) - GAP_Y / 2 + off;
        const xn = x1 + GAP_X;
        const xb = t.x - GAP_X;
        d =
          `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${xn - bend} ${yc}, ${xn} ${yc} ` +
          `L ${xb} ${yc} C ${xb + bend} ${yc}, ${t.x - bend} ${y2}, ${t.x} ${y2}`;
      }
    } else {
      // Two boxes of one column (only in the last one): a loop out to the right, wider
      // when it goes up, so the two arrows of a two-box cycle do not lie on each other.
      looped = true;
      const x = s.x + s.w;
      const y1 = s.y + s.h / 2;
      const y2 = t.y + t.h / 2;
      const out = y2 > y1 ? LOOP : LOOP * 2;
      d = `M ${x} ${y1} C ${x + out} ${y1}, ${x + out} ${y2}, ${x} ${y2}`;
    }
    return {
      from: needed,
      to: needer,
      d,
      cycle: inCycle.has(`${needer} ${needed}`),
    };
  });
  return {
    boxes,
    arrows,
    columns,
    width:
      Math.max(0, steps.length * (BOX_W + GAP_X) - GAP_X) +
      (looped ? LOOP * 2 : 0),
    height: Math.max(0, most * (BOX_H + GAP_Y) - (bottom ? 0 : GAP_Y)),
  };
}

type Part = {
  step: number | null;
  low_level_id: string | null;
  plan_id: string | null;
  plan_state: string | null;
};

/** The one state tag of a component's box: how far its plan is. */
export function boxState(c: Part): {
  kind: "none" | "work" | "ok";
  text: string;
} {
  if (!c.low_level_id) return { kind: "none", text: "no low-level TDD" };
  if (!c.plan_id) return { kind: "none", text: "no plan" };
  return {
    kind: c.plan_state === "ratified" ? "ok" : "work",
    text: `plan ${c.plan_state}`,
  };
}

const counted = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** The lead line of the Plans page (spec copy). A plan that is not ratified is a draft. */
export function leadText(components: Part[]): string {
  const steps = Math.max(0, ...components.map((c) => c.step ?? 0));
  const plans = components.filter((c) => c.plan_id);
  const ratified = plans.filter((c) => c.plan_state === "ratified").length;
  return (
    `${counted(components.length, "component", "components")} in ` +
    `${counted(steps, "build step", "build steps")}. ` +
    `${counted(plans.length, "plan", "plans")}: ${ratified} ratified, ` +
    `${plans.length - ratified} draft. An arrow goes from a component to the ones that need it.`
  );
}
