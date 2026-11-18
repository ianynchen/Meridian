import type { components } from "./generated/api";

export type BlockOut = components["schemas"]["BlockOut"];
export type ChildOut = components["schemas"]["ChildOut"];

/** The labels of the blocks that no child takes: the items a child can start from. */
export function startableItems(
  blocks: BlockOut[],
  children: ChildOut[],
): Set<string> {
  const taken = new Set(children.map((c) => c.item));
  return new Set(
    blocks.map((b) => b.label).filter((label) => !taken.has(label)),
  );
}

/** The child started from the item `label`, if any. */
export function childFor(
  label: string,
  children: ChildOut[],
): ChildOut | undefined {
  return children.find((c) => c.item === label);
}
