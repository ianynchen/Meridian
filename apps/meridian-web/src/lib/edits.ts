// Item fields <-> one text box per field. The API does not declare field types, so
// arrays are the lists: comma-separated text; everything else is one text value.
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

export function textToFields(
  text: Record<string, string>,
  listFields: string[],
): Record<string, string | string[]> {
  return Object.fromEntries(
    Object.entries(text).map(([k, v]) => [
      k,
      listFields.includes(k)
        ? v
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : v,
    ]),
  );
}
