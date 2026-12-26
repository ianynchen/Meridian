import type { components } from "./generated/api";
import { fieldLabel, typeName } from "./readable";

export type Quality = components["schemas"]["ReviewQualityOut"];
export type Result = components["schemas"]["QualityResultOut"];
type Prompt = components["schemas"]["QualityPromptOut"];
/** The counts that a row of the reviews and a row of the prompts have in common. */
export type Counts = Pick<
  Prompt,
  | "items"
  | "useful"
  | "wrong_document"
  | "bad_question"
  | "nothing"
  | "not_decided"
>;
/** The answers of a result: `missed` for a missed one, else the three others. */
export type Answers = {
  need?: string;
  document?: string;
  form?: string;
  missed?: string;
};
export type Choice = { value: string; label: string };

/** The document types, from the top of the chain. */
export const TYPES = [
  "prd",
  "frd",
  "tdd",
  "low-level-tdd",
  "plan",
  "integration-plan",
] as const;

export const NEEDS: Choice[] = [
  { value: "decision", label: "A decision is needed" },
  { value: "correction", label: "A correction is needed" },
  { value: "nothing", label: "Nothing is needed" },
  { value: "not-decided", label: "It is not clear what is needed" },
];
export const FORMS: Choice[] = [
  { value: "good", label: "Raised in a good way" },
  { value: "wrong-document", label: "Raised in the wrong document" },
  {
    value: "question-for-a-correction",
    label: "A question where a correction is enough",
  },
  { value: "wrong-person", label: "A question for the wrong person" },
  { value: "no-options", label: "A question with no options" },
];
export const MISSED: Choice[] = [
  { value: "missed", label: "The review missed it" },
  { value: "came-later", label: "The problem came later" },
  { value: "nothing", label: "It is not a problem, or it was already raised" },
];

const words = (choices: Choice[], value = "") =>
  choices.find((c) => c.value === value)?.label ?? value;

export const formText = (form: string) => words(FORMS, form);

/** "Low-level TDD": the type's name, to start a line. */
export const typeLabel = (id: string) => fieldLabel(typeName(id));

// -- the answers of a result

const agent = (r: Result): Answers =>
  r.view === "missed"
    ? { missed: r.missed ?? "" }
    : { need: r.need ?? "", document: r.document ?? "", form: r.form ?? "" };

/** The answers that count: the owner's, else the agent's. */
export const answers = (r: Result): Answers => r.corrected ?? agent(r);

/** Where these are the answer, the document and the form say nothing. */
export const needsNoMore = (need?: string) =>
  need === "nothing" || need === "not-decided";

/** The answers as sentences. */
export function answerText(a: Answers): string {
  if (a.missed !== undefined) return `${words(MISSED, a.missed)}.`;
  const need = words(NEEDS, a.need);
  if (needsNoMore(a.need)) return `${need}.`;
  return `${need} in the ${typeName(a.document ?? "")}. ${formText(a.form ?? "")}.`;
}

/** The agent's answer in words. */
export const agentText = (r: Result) => answerText(agent(r));

/** What to send for a changed answer. The form hides the document and the form when nothing more
 * is needed: the agent's own go with it, so only the need can differ. */
export const change = (r: Result, after: Answers): Answers =>
  needsNoMore(after.need) ? { ...agent(r), need: after.need } : after;

// -- the lists

export const FILTERS = [
  { value: "all", label: "All" },
  { value: "useful", label: "Useful" },
  { value: "wrong_document", label: "Wrong document" },
  { value: "bad_question", label: "Bad question" },
  { value: "nothing", label: "Nothing needed" },
  { value: "not-clear", label: "Not clear" },
  { value: "missed", label: "Missed" },
];

/** The filters that a result passes: the count of the table that it is in, and its form. */
function groups(r: Result): string[] {
  const a = answers(r);
  if (r.view === "missed") return a.missed === "missed" ? ["missed"] : [];
  if (a.need === "nothing") return ["nothing"];
  if (a.need === "not-decided") return ["not-clear"];
  if (!a.form) return [];
  if (a.form === "good") return ["useful"];
  return [
    a.form,
    a.form === "wrong-document" ? "wrong_document" : "bad_question",
  ];
}

/** The results of one of `FILTERS`, or of one form that is a fault. */
export const resultsOf = (results: Result[], filter: string): Result[] =>
  filter === "all"
    ? results
    : results.filter((r) => groups(r).includes(filter));

/** The results that the agent is not sure of and that the owner did not answer. */
export const notSure = (results: Result[]): Result[] =>
  results.filter((r) => !r.sure && r.corrected === null);

/** The document type and the filter of a URL query; PRD and All for what is not there. */
export function viewOf(query: { get(name: string): string | null }) {
  const type = TYPES.find((t) => t === query.get("type")) ?? TYPES[0];
  const filter = query.get("filter") ?? "";
  const known = [...FILTERS, ...FORMS.filter((f) => f.value !== "good")];
  return {
    type,
    filter: known.some((f) => f.value === filter) ? filter : "all",
  };
}

export const viewQuery = (type: string, filter: string): string =>
  `?${new URLSearchParams({ type, filter })}`;

export const isEmpty = (q: Quality): boolean =>
  [q.rows, q.results, q.not_asked, q.later_text].every((l) => l.length === 0);

// -- the texts

export const usefulText = (useful: number, percent: number | null): string =>
  percent === null
    ? `${useful} (too few items for a percentage)`
    : `${useful} (${percent}%)`;

/** "" while the owner answered nothing. */
export const agreementText = (a: Quality["agreement"]): string =>
  a.corrections === 0
    ? ""
    : `You and the agent agree on ${a.same} of ${a.corrections}.`;

type Named = Pick<
  Prompt,
  "verb" | "prompt" | "version" | "hash" | "declaration" | "model"
>;

/** "review v10". */
export function promptText(
  p: Pick<Prompt, "verb" | "prompt" | "version">,
): string {
  if (p.prompt) return `${p.prompt.replace(/-system$/, "")} v${p.version}`;
  return p.verb ? `${p.verb}, prompt not known` : "Prompt not known";
}

/** The small line of a prompt in the table of `all`: with the hash of its text when another text has
 * the same name. */
export function promptDetail(p: Named, all: Named[]): string {
  const same = all.some(
    (o) => promptText(o) === promptText(p) && o.hash !== p.hash,
  );
  return [
    p.declaration !== null && `declaration ${p.declaration}`,
    p.model,
    same && p.hash && `text ${p.hash}`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** The item in the document that holds it; the document, for a result with no item. */
export const itemHref = (r: Result): string =>
  r.thread_id
    ? `/documents/${r.thread_document_id}#item-${r.thread_id}`
    : `/documents/${r.document_id}`;

const EXCERPT = 220;

/** An item's text without its evidence markers. */
export const fullNote = (note: string): string =>
  note.replace(/\s*\[evidence:[^\]]*\]/g, "").trim();

/** The start of an item's text on one line. */
export function excerpt(note: string): string {
  const text = fullNote(note).replace(/\s+/g, " ");
  return text.length > EXCERPT ? `${text.slice(0, EXCERPT).trimEnd()}…` : text;
}

/** The name of a result: the problem in one sentence. */
export const resultName = (r: Result): string =>
  r.view === "later-text" ? `“${r.quote}”` : r.topic || excerpt(r.note ?? "");
