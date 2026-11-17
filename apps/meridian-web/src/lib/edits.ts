// Item fields <-> one text box per field. The section's `list_fields` are the lists:
// comma-separated text; everything else is one text value.
export function fieldsToText(
  fields: Record<string, unknown>,
): Record<string, string> {
  return Object.fromEntries(
    Object.entries(fields).map(([k, v]) => [
      k,
      Array.isArray(v) ? v.join(", ") : String(v ?? ""),
    ]),
  );
}

// An empty box is sent as null ("not given"): an optional field may be absent, and the
// API refuses a required one either way.
export function textToFields(
  text: Record<string, string>,
  listFields: string[],
): Record<string, string | string[] | null> {
  return Object.fromEntries(
    Object.entries(text).map(([k, v]) => {
      if (v.trim() === "") return [k, null];
      return [
        k,
        listFields.includes(k)
          ? v
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean)
          : v,
      ];
    }),
  );
}
