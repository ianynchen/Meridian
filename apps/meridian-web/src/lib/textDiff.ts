import { diffWords } from "diff";

/** The parts of two texts, by words. A line that is only wrapped again is no change. */
export const textDiff = (before: string, after: string) =>
  diffWords(unwrapped(before), unwrapped(after));

/** The text with each paragraph and each list item on one line: the page wraps it to its own width. */
export const unwrapped = (text: string): string =>
  text.replace(/(?<!\n)\n(?![ \t]*(?:\n|$|[-*#|>] |#+ |\d+\. ))[ \t]*/g, " ");
