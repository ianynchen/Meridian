// Item fields <-> one text box per field. The section's `list_fields` are the lists:
// one entry per line (an entry may hold a comma); a shape field is lines, `shape: <name>` first, then `name: value`
// per sub-field; everything else is one text value.
export function fieldsToText(
  fields: Record<string, unknown>,
  shapeFields: string[] = [],
): Record<string, string> {
  return Object.fromEntries(
    Object.entries(fields).map(([k, v]) => {
      if (shapeFields.includes(k) && v !== null && typeof v === "object") {
        const { shape, ...rest } = v as Record<string, unknown>;
        return [
          k,
          [["shape", shape], ...Object.entries(rest)]
            .map(([n, x]) => `${n}: ${String(x ?? "")}`)
            .join("\n"),
        ];
      }
      return [k, Array.isArray(v) ? v.join("\n") : String(v ?? "")];
    }),
  );
}

// An empty box is sent as null ("not given"): an optional field may be absent, and the
// API refuses a required one either way.
export function textToFields(
  text: Record<string, string>,
  listFields: string[],
  shapeFields: string[] = [],
): Record<string, string | string[] | Record<string, string> | null> {
  return Object.fromEntries(
    Object.entries(text).map(([k, v]) => {
      if (v.trim() === "") return [k, null];
      if (shapeFields.includes(k))
        return [
          k,
          Object.fromEntries(
            v
              .split("\n")
              .filter((l) => l.trim() !== "")
              .map((l) => {
                const at = l.indexOf(": ");
                if (at < 0)
                  throw new Error(`${k}: the line "${l}" needs "name: value".`);
                return [l.slice(0, at).trim(), l.slice(at + 2).trim()];
              }),
          ),
        ];
      return [
        k,
        listFields.includes(k)
          ? v
              .split("\n")
              .map((s) => s.trim())
              .filter(Boolean)
          : v,
      ];
    }),
  );
}

// A `block` field's text is its ids, one per line (as `fieldsToText` writes a list).
export function idsOf(text: string): string[] {
  return text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
}

// The field's text after its check box for `id` is ticked (`on`) or cleared; a single
// field holds at most one id.
export function toggled(
  text: string,
  id: string,
  on: boolean,
  many: boolean,
): string {
  const rest = idsOf(text).filter((x) => x !== id);
  return (on ? (many ? [...rest, id] : [id]) : rest).join("\n");
}
