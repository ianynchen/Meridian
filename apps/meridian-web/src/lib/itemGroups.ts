import type { components } from "./generated/api";

export type ItemOut = components["schemas"]["ItemOut"];

// shortcut: closed items are hidden; show them again when the owner needs the history.
// The API sorts open items by section, then by rating, so each section is one run.
export function openItemGroups(items: ItemOut[]): [string, ItemOut[]][] {
  const groups: [string, ItemOut[]][] = [];
  for (const item of items.filter((i) => i.state === "open")) {
    const section = item.section ?? "Removed text";
    const last = groups.at(-1);
    if (last?.[0] === section) last[1].push(item);
    else groups.push([section, [item]]);
  }
  return groups;
}
