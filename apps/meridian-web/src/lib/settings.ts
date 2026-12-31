import type { components } from "./generated/api";

export type SettingsOut = components["schemas"]["SettingsOut"];
export type SettingsIn = components["schemas"]["SettingsIn"];
export type InEffect = components["schemas"]["InEffect"];
export type Limits = components["schemas"]["LimitsBody"];

/** A limit: a whole number, "none" (no limit), or null (not set: the key is not in the file). */
export type Limit = number | "none" | null;

export const SAVED =
  "Saved. New runs use these settings; runs in progress keep the settings they started with. The switches for app tests and for local services also act on runs in progress.";
export const READ_ONLY_NOTE =
  "Change these in meridian.toml, then restart meridian serve.";

/** What the owner typed in a limit field. */
export function parseLimit(text: string): Limit | "invalid" {
  const t = text.trim();
  if (t === "") return null;
  if (t === "none") return "none";
  return /^-?\d+$/.test(t) ? Number(t) : "invalid";
}

/** What the owner typed in a field for a whole number from 1 to `most`. */
export function parseCount(text: string, most: number): number | "invalid" {
  const t = text.trim();
  const n = Number(t);
  return /^\d+$/.test(t) && n >= 1 && n <= most ? n : "invalid";
}

/** The label of each limit key, in the order the page shows them. */
export const LIMIT_LABELS: Record<keyof Limits, string> = {
  time_cap_seconds: "Time cap (min)",
  max_attempts: "Attempts",
  prompt_chars: "Prompt characters",
  tool_calls: "Tool calls",
  read_chars: "Read characters",
  input_tokens: "Input tokens",
  output_tokens: "Output tokens",
};

export function limitLabel(key: string): string {
  return LIMIT_LABELS[key as keyof Limits] ?? key;
}

/** The options of a profile select: the profiles, and the value itself when it names
 * none of them (after a row is renamed or removed), so the select does not show "not set". */
export function profileOptions(
  names: string[],
  value: string | null | undefined,
): { value: string; label: string }[] {
  const options = names.map((n) => ({ value: n, label: n }));
  if (value && !names.includes(value))
    options.push({ value, label: `${value} (not in the list)` });
  return options;
}

export function limitText(value: Limit | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

export function inEffectNote(e: InEffect): string {
  return `in effect: ${e.value} (from ${e.source})`;
}

/** The save body: the settings without the read-only keys. */
export function toRequest(s: SettingsOut): SettingsIn {
  const body: Partial<SettingsOut> = { ...s };
  delete body.operator;
  delete body.portal_origin;
  delete body.in_effect;
  delete body.verb_types;
  return body as SettingsIn;
}

/** The time cap in minutes (the file keeps seconds): 1800 is "30", 90 is "1.5". */
export function minutesText(value: Limit | undefined): string {
  if (value === null || value === undefined) return "";
  return value === "none" ? "none" : minutes(value);
}

/** Seconds as minutes, with at most 2 decimals (100 s is "1.67"; it goes back to 100 s). */
function minutes(seconds: number): string {
  return String(Math.round((seconds / 60) * 100) / 100);
}

/** What the owner typed in a minutes field, as the seconds the file keeps. */
export function parseMinutes(text: string): Limit | "invalid" {
  const t = text.trim();
  if (t === "") return null;
  if (t === "none") return "none";
  if (!/^-?\d+(\.\d+)?$/.test(t)) return "invalid";
  const seconds = Math.round(Number(t) * 60);
  // a positive value under a second would become 0, which the reader refuses
  return Number(t) > 0 && seconds === 0 ? "invalid" : seconds;
}

/** A time cap in effect ("1800", or "no limit") shown in minutes. */
export function effectMinutes(value: string): string {
  return /^\d+$/.test(value) ? minutes(Number(value)) : value;
}

export type Info = { name: string; help: string };

/** The agent types in the order the page shows them. */
export const AGENT_TYPE_ORDER = [
  "drafter",
  "designer",
  "editor",
  "reviewer",
  "recorder",
  "researcher",
  "coder",
];

const TYPE_INFO: Record<string, Info> = {
  drafter: {
    name: "Drafter",
    help: "Writes first text: the PRD draft, the FRD and each feature.",
  },
  designer: {
    name: "Designer",
    help: "Writes designs: options, TDDs, low-level TDDs and plans.",
  },
  editor: {
    name: "Editor",
    help: "Changes a document: revisions from your note, plan fixes.",
  },
  reviewer: {
    name: "Reviewer",
    help: "Checks a document and raises items for you.",
  },
  recorder: {
    name: "Recorder",
    help: "Writes records: decisions, explanations, the owner brief.",
  },
  researcher: {
    name: "Researcher",
    help: "Finds facts on the web and in the source code.",
  },
  coder: {
    name: "Coder",
    help: "Writes the code of a work order in a clone of its repo.",
  },
};

/** Each verb, in the order the page shows it under its type. */
const VERB_INFO: Record<string, Info> = {
  draft: { name: "Draft", help: "Writes the first draft of a PRD." },
  extract: { name: "Extract", help: "Makes the FRD from the ratified PRD." },
  detail: { name: "Detail", help: "Writes the requirements of one feature." },
  options: { name: "Options", help: "Proposes design options for a TDD." },
  design: { name: "Design", help: "Writes the design of a TDD." },
  "design-details": {
    name: "Design details",
    help: "Writes the details of a TDD design.",
  },
  "low-level-design": {
    name: "Low-level design",
    help: "Writes a low-level TDD.",
  },
  plan: { name: "Plan", help: "Writes the plan of a low-level TDD." },
  revise: { name: "Revise", help: "Changes a document as your note asks." },
  "plan-fix": { name: "Plan fix", help: "Fixes a plan after a review." },
  review: { name: "Review", help: "Reviews a revision and raises items." },
  "system-review": {
    name: "System review",
    help: "Reviews all the plans of a TDD together.",
  },
  builder: {
    name: "Builder",
    help: "Reads a low-level TDD or a plan as a builder; lists open questions.",
  },
  executor: {
    name: "Executor",
    help: "Reads each work order of a plan as the coding agent; lists what it would have to guess.",
  },
  consistency: {
    name: "Consistency",
    help: "Finds text that a fix left out of date, before a review of a TDD or a low-level TDD.",
  },
  rate: { name: "Rate", help: "Rates the findings of a review again." },
  complete: { name: "Complete", help: "Finds gaps in a low-level TDD." },
  examples: {
    name: "Examples",
    help: "Finds cases where the clear text of an FRD gives a result that can surprise you.",
  },
  appraise: {
    name: "Appraise",
    help: "Judges what each item of a review round was worth, and what the review did not ask.",
  },
  "match-defects": {
    name: "Match defects",
    help: "Finds which known defects a test review of an improvement reported.",
  },
  improve: {
    name: "Improve",
    help: "Writes a better text of a prompt from the bad results of its reviews.",
  },
  decisions: {
    name: "Decisions",
    help: "Records the design decisions of a document.",
  },
  explain: { name: "Explain", help: "Explains each finding in plain words." },
  owner_brief: {
    name: "Owner brief",
    help: "Writes the short brief of a TDD or a low-level TDD for you.",
  },
  "check-propose": {
    name: "Check propose",
    help: "Proposes the command that runs the checks of a repo, after a scan.",
  },
  research: {
    name: "Research",
    help: "Researches the subjects of a PRD or a TDD before its first draft.",
  },
  "research-skip": {
    name: "Research skip",
    help: "Checks which research subjects are needed.",
  },
  describe: {
    name: "Describe",
    help: "Describes the existing code of a source.",
  },
  lookup: { name: "Lookup", help: "Looks up one fact." },
  code: {
    name: "Code",
    help: "Writes and commits the code of a work order. Its profile comes from [development.coder] in meridian.toml, not from this page.",
  },
};

function plainName(key: string): string {
  const words = key.replace(/[-_]/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function typeInfo(key: string): Info {
  return TYPE_INFO[key] ?? { name: plainName(key), help: "" };
}

export function verbInfo(key: string): Info {
  return VERB_INFO[key] ?? { name: plainName(key), help: "" };
}

/** The verbs in the page's order: the known ones first, then any other. */
export function verbOrder(keys: string[]): string[] {
  const known = Object.keys(VERB_INFO);
  return [
    ...known.filter((k) => keys.includes(k)),
    ...keys.filter((k) => !known.includes(k)).sort(),
  ];
}

/** Where a value in effect comes from, in words; empty for the plain cases. */
export function sourceLabel(source: string): string {
  if (source.startsWith("type "))
    return `from ${typeInfo(source.slice(5)).name}`;
  if (source === "[agents]") return "from All agents";
  if (source === "default") return "default";
  return "";
}

const KNOWN_MODELS: Record<string, string[]> = {
  claude: [
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
    "claude-fable-5-2",
  ],
  codex: ["gpt-5-codex"],
};

/** The models to choose from for a backend: the known ones and those in use. A list of
 * suggestions: a new model id can still be typed. */
export function modelOptions(backend: string, inUse: string[]): string[] {
  return [...new Set([...(KNOWN_MODELS[backend] ?? []), ...inUse])];
}
