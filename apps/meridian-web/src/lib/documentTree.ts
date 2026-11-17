/** The documents in list order: each under its parent, to any depth, with its depth. */
export function documentTree<
  T extends { id: string; parent_id?: string | null },
>(documents: T[]): { document: T; depth: number }[] {
  const out: { document: T; depth: number }[] = [];
  const add = (parent: string | null, depth: number) => {
    for (const d of documents) {
      if ((d.parent_id ?? null) !== parent) continue;
      out.push({ document: d, depth });
      add(d.id, depth + 1);
    }
  };
  add(null, 0);
  return out;
}
