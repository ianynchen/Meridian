import type { components } from "./generated/api";
import { dayOf } from "./systemReview";

export type Readiness = components["schemas"]["ReadinessOut"];
export type Prompt = components["schemas"]["PromptOut"];
export type Improvement = components["schemas"]["ImprovementOut"];
export type PromptVersion = components["schemas"]["PromptVersionOut"];
type Report = Improvement["report"];
type CheckedCase = Report["checked"][number];

// -- the button "Evolve"

export type EvolveState = {
  kind: "off" | "ready" | "running" | "offer";
  words: string;
};

/** The step in words: "Round 4 of 12", "Repeat", "Final check". */
export function stepText(at: Pick<Report, "step" | "round" | "rounds">) {
  if (at.step === "check") return "Final check";
  if (at.step === "repeat") return "Repeat";
  return at.round === 0 ? "Starting" : `Round ${at.round} of ${at.rounds}`;
}

/** What the header shows. The API decides if it is ready; the words say why not. */
export function evolveState(r: Readiness): EvolveState {
  if (r.running) return { kind: "running", words: stepText(r.running) };
  if (r.offer) return { kind: "offer", words: "Check new prompt" };
  if (r.ready)
    return {
      kind: "ready",
      words: `${r.reviews} new ${r.reviews === 1 ? "review" : "reviews"}`,
    };
  return {
    kind: "off",
    words:
      r.reviews < r.needed
        ? `${r.reviews} of ${r.needed} reviews`
        : "no bad results",
  };
}

/** The state can change with no press of the owner. */
export const changesByItself = (r: Readiness): boolean =>
  r.running !== null || r.automatic;

/** What a screen reader says after a change of the state; "" for no change, so not each round. */
export function announcement(
  before: EvolveState | null,
  after: EvolveState,
): string {
  if (!before || before.kind === after.kind) return "";
  if (after.kind === "running") return "The review prompt is evolving now.";
  if (after.kind === "offer") return "A new text waits for you.";
  if (before.kind === "running") return "The improvement ended.";
  return after.kind === "ready"
    ? `Evolve is on: ${after.words}.`
    : `Evolve is off: ${after.words}.`;
}

/** The time of an improvement, to the nearest half hour: 9 minutes for each round, and 70 for the
 * repeats and the final check. An estimate: the first real one, with half as much again for the
 * two TDDs. */
export function timeText(rounds: number): string {
  const minutes = 70 + 9 * rounds;
  const hours = Math.round(minutes / 30) / 2;
  return `about ${hours} ${hours === 1 ? "hour" : "hours"}`;
}

// -- the page "Prompts"

const DOING: Record<Report["step"], string> = {
  learn: "an agent writes a new text and Meridian tests it.",
  repeat:
    "Meridian tests the best texts again, because one good score can be luck.",
  check: "Meridian compares the best new text with the current text.",
};

/** The state or the result of an improvement in one sentence. */
export function outcomeText({ state, report }: Improvement): string {
  if (state === "running")
    return report.step === "learn" && report.round === 0
      ? "Starting: Meridian reviews the documents with the current text."
      : `${stepText(report)}: ${DOING[report.step]}`;
  if (state === "failed")
    return "The improvement failed. The prompt did not change.";
  const verdict = report.verdict;
  if (state === "stopped" || !verdict)
    return "The improvement was stopped. The prompt did not change.";
  if (verdict.outcome === "clearly-better")
    return `The new text is clearly better: ${Math.round(100 * verdict.fewer_bad)}% fewer bad findings.`;
  if (verdict.outcome === "smaller-gain")
    // the reason below it has the number
    return "The new text is better, but the gain is small.";
  return "No gain shown: Meridian keeps the current text.";
}

/** Why it ended so: the reasons of the result, or the error. */
export const reasonsOf = ({ error, report }: Improvement): string[] =>
  error ? [error] : (report.verdict?.reasons ?? []);

/** What the owner decided on its text; "" before a decision. */
export function decisionText(one: Improvement): string {
  if (one.decision === "refused") return `Refused: ${one.decision_reason}`;
  if (one.decision === "approved" && one.decided_at)
    return `Approved ${dayOf(one.decided_at)}: version ${one.version}.`;
  return "";
}

/** An automatic start does not come after an improvement that failed or was stopped. */
export const automaticHeld = (r: Readiness, newest: Improvement): boolean =>
  r.automatic && (newest.state === "failed" || newest.state === "stopped");

/** "improvement of 26 Dec": the one that made this version; null for the file of Meridian. */
export function madeBy(
  { improvement_id: id }: PromptVersion,
  all: Improvement[],
): string | null {
  const one = all.find((i) => i.id === id);
  return one ? `improvement of ${dayOf(one.started_at)}` : null;
}

/** Where the text of a version comes from, for the list of versions. */
export function versionSource(one: PromptVersion, all: Improvement[]): string {
  const made = madeBy(one, all);
  return made && one.decided_at
    ? `${made}, approved ${dayOf(one.decided_at)}`
    : "the file of Meridian";
}

/** Why no other version can be used now; "" when it can. */
export function versionsHeld(r: Readiness): string {
  if (r.running)
    return "You can use another version when the improvement ends.";
  if (r.offer)
    return "Approve or refuse the new text first. Then you can use another version.";
  return "";
}

/** Each number for the current and for the new text. `known`: how many known defects there are. */
export type ComparedRow = {
  name: string;
  bad: [string, string];
  defects: [string, string];
  known: number;
  findings: [string, string];
  score: [string, string];
};

const sum = (values: number[]) => values.reduce((a, b) => a + b, 0);

function compared(
  name: string,
  counted: CheckedCase[],
  withDefects: CheckedCase[],
): ComparedRow {
  const both = (value: (text: "old" | "new") => number, digits: number) =>
    [value("old").toFixed(digits), value("new").toFixed(digits)] as [
      string,
      string,
    ];
  return {
    name,
    bad: both((t) => sum(counted.map((c) => c[t].bad)), 1),
    defects: both((t) => sum(withDefects.map((c) => c[t].defects_found)), 1),
    known: sum(withDefects.map((c) => c.defects)),
    findings: both((t) => sum(counted.map((c) => c[t].findings)), 1),
    score: both(
      (t) => sum(counted.map((c) => c[t].score)) / Math.max(counted.length, 1),
      2,
    ),
  };
}

/** The final check for each document, and in total what the result counts: the known defects of
 * all documents, all else of the check documents only. */
export function comparisonOf(checked: CheckedCase[]) {
  const of = (use: CheckedCase["use"]) => checked.filter((c) => c.use === use);
  return {
    groups: (["check", "learn"] as const)
      .map((use) => ({
        use,
        rows: of(use).map((c) => compared(caseName(c.case), [c], [c])),
      }))
      .filter((g) => g.rows.length > 0),
    total: compared("Total", of("check"), checked),
  };
}

/** "Import PRD" for `import-prd`; "Your PRD" for `real-prd`, one of the owner's. */
export function caseName(name: string): string {
  const real = /^real-(learning-)?(prd|frd|tdd)$/.exec(name);
  if (real)
    return `Your ${real[2].toUpperCase()}${real[1] ? " (learning)" : ""}`;
  const words = name
    .split("-")
    .map((w) => (/^(prd|frd|tdd)$/.test(w) ? w.toUpperCase() : w))
    .join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const PARTS: Record<string, string> = {
  "review-find.md": "What to look for",
  "review-worth.md": "What is worth a finding",
  "review-write.md": "How to write a finding",
};

export const partName = (file: string): string => PARTS[file] ?? file;
