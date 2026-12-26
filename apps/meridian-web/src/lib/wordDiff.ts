export type DiffPart = { kind: "kept" | "removed" | "added"; text: string };

/** The word difference of two texts, by their longest common subsequence. Kept text has the spaces
 * and the lines of `after`: a line that is only wrapped again is no change. */
export function wordDiff(before: string, after: string): DiffPart[] {
  const a = words(before);
  const b = words(after);
  // shortcut: one cell for each pair of words, enough for prompt parts of some hundred words;
  // a whole document needs a library
  const common = Array.from({ length: a.length + 1 }, () =>
    new Array<number>(b.length + 1).fill(0),
  );
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      common[i][j] = same(a[i], b[j])
        ? common[i + 1][j + 1] + 1
        : Math.max(common[i + 1][j], common[i][j + 1]);

  const parts: DiffPart[] = [];
  const add = (kind: DiffPart["kind"], text: string) => {
    const last = parts.at(-1);
    if (last?.kind === kind) last.text += text;
    else parts.push({ kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && same(a[i], b[j])) {
      add("kept", b[j]);
      i++;
      j++;
    } else if (
      i < a.length &&
      (j === b.length || common[i + 1][j] >= common[i][j + 1])
    )
      add("removed", a[i++]);
    else add("added", b[j++]);
  }
  return parts;
}

/** The text with each paragraph and each list item on one line: the page wraps it to its own width. */
export const unwrapped = (text: string): string =>
  text.replace(/(?<!\n)\n(?![ \t]*(?:\n|$|[-*#|>] |#+ |\d+\. ))[ \t]*/g, " ");

/** Each word with the white space after it. */
const words = (text: string): string[] => text.match(/\s*\S+\s*/g) ?? [];

const same = (a: string, b: string) => a.trim() === b.trim();
