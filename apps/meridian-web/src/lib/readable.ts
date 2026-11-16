// The API's markdown carries a `<!-- mdid:… -->` marker before every block (block ids for
// tools); readers do not need them.
export function readable(markdown: string): string {
  return markdown.replace(/<!-- mdid:[^>]*-->\n?/g, "");
}
