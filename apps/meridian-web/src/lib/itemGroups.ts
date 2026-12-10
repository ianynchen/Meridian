import type { components } from "./generated/api";

export type ItemOut = components["schemas"]["ItemOut"];

// shortcut: closed items are hidden; show them again when the owner needs the history.
// The API sorts open items by section, then by rating, so each section is one run.
// `shown`: an item that a link names (`#item-<id>`), shown also when it is closed.
export function openItemGroups(
  items: ItemOut[],
  shown: string | null = null,
): [string, ItemOut[]][] {
  const groups: [string, ItemOut[]][] = [];
  for (const item of items.filter(
    (i) => i.state === "open" || i.id === shown,
  )) {
    const section = item.section ?? "Removed text";
    const last = groups.at(-1);
    if (last?.[0] === section) last[1].push(item);
    else groups.push([section, [item]]);
  }
  return groups;
}
