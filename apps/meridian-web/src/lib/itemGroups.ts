import type { components } from "./generated/api";

export type ItemOut = components["schemas"]["ItemOut"];

// shortcut: closed items are hidden; show them again when the owner needs the history.
// The API sorts open items by section, then by rating, and gives the closed ones last.
// `shown`: the items shown also when they are closed: one that a link names (`#item-<id>`),
// and the examples that the owner answered in this visit of the page.
export function openItemGroups(
  items: ItemOut[],
  shown: readonly string[] = [],
): [string, ItemOut[]][] {
  const groups: [string, ItemOut[]][] = [];
  for (const item of items.filter(
    (i) => i.state === "open" || shown.includes(i.id),
  )) {
    const section = item.section ?? "Removed text";
    const group = groups.find(([title]) => title === section);
    if (group) group[1].push(item);
    else groups.push([section, [item]]);
  }
  return groups;
}
