type Block = {
  label: string;
  fields: Record<string, string | string[]> | null;
};

/** Options side by side: one column per item (rejected last), one row per declared field. */
export function comparison(
  fields: string[],
  blocks: Block[],
  choice: { field: string; rejected: string },
): {
  columns: { label: string; rejected: boolean }[];
  rows: { field: string; cells: string[] }[];
} {
  const isRejected = (b: Block) => b.fields?.[choice.field] === choice.rejected;
  const ordered = [
    ...blocks.filter((b) => !isRejected(b)),
    ...blocks.filter(isRejected),
  ];
  return {
    columns: ordered.map((b) => ({ label: b.label, rejected: isRejected(b) })),
    rows: fields.map((field) => ({
      field,
      cells: ordered.map((b) => {
        const v = b.fields?.[field];
        return Array.isArray(v) ? v.join(", ") : (v ?? "");
      }),
    })),
  };
}
