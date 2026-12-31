// The "What needs you" view (what-needs-you.md, MERIDIAN-93): what gates ratification, and
// where each decided Design Decision came from. Pure functions; the page renders them.

/** The fields of an item that the view reads (`ItemOut`). */
export type ViewItem = {
  id: string;
  kind: string;
  item_class?: string | null;
  severity?: string | null;
  state: string;
  reason?: string | null;
  text: string;
  gates: boolean;
  replies: string[];
  reply_authors: string[];
  created_at: string;
  explanation?: { plain: string } | null;
  example?: { requirement: string; when: string; then: string } | null;
};

/** A decided Design Decision: its item id, its block, and its text fields. */
export type Decision = {
  id: string;
  blockId: string;
  question: string;
  choice: string;
  rationale: string;
  // A decision of the parent TDD that a low-level TDD cites (§3.2, "from the TDD").
  fromParent: boolean;
};

export type OriginKind = "never-asked" | "agent-call" | "answer";

export type DecisionWithOrigin = Decision & {
  // The section of the block, when it is not Design Decisions (a clarification).
  sectionId?: string;
  origin: OriginKind;
  // "answered by human:owner", "agent's call, kept by human:owner", or never asked.
  originText: string;
  // The first sentence of the answer, for an answer.
  answer: string | null;
};

const ORDER: OriginKind[] = ["never-asked", "agent-call", "answer"];
// The runner's own test (revise.py `_CALLS_WORDS`): no case, with ' or ’.
const AGENT_CALL = /agent['’]s call/i;
const HEX8 = /\b[0-9a-f]{8}\b/gi;
const DECISION_ID = /\bDD-[A-Za-z0-9]+-\d+\b/g;

/** The first sentence of `text`, on one line: up to the first `.`, `!` or `?` that ends a
 * word; all of `text` when it has none. */
export function firstSentence(text: string): string {
  const flat = text.replace(/\s+/g, " ").trim();
  const end = /[.!?](?=\s|$)/.exec(flat);
  return end ? flat.slice(0, end.index + 1) : flat;
}

/** The line the view shows for an item: the case of a surprising example, else the first
 * sentence of its note. Readable-items' "In plain words" goes first here once items carry
 * an explanation (§3.1). */
export function waitingLine(item: ViewItem): string {
  if (item.example)
    return `Example: ${item.example.when} → ${item.example.then}`;
  return firstSentence(item.explanation?.plain || item.text);
}

/** What became of the example `id` that the owner answered in this visit of the page: its
 * state and its reason; null with no answer, and while the page still has the old state. */
export function answeredNote(
  items: ViewItem[],
  id: string | null,
): string | null {
  const item = items.find((i) => i.id === id);
  if (!item?.example || item.state === "open") return null;
  return `Example ${item.example.requirement}: ${item.state} — ${item.reason}`;
}

/** Why the last review made no surprising examples (`reason`), and what to do; null when its
 * session did not fail. */
export function examplesNote(reason: string | null): string | null {
  if (reason === null) return null;
  return `The examples were not made: ${reason.replace(/\.$/, "")}. Press Review to try again.`;
}

/** The open items that gate ratification, then the other open questions (§3.1). */
export function waitingOnYou<T extends ViewItem>(items: T[]): T[] {
  const open = items.filter((i) => i.state === "open");
  return [
    ...open.filter((i) => i.gates),
    ...open.filter((i) => !i.gates && i.kind === "question"),
  ];
}

type SectionLike = {
  id: string;
  blocks: {
    block_id: string;
    label: string;
    markdown?: string | null;
    fields?: Record<string, unknown> | null;
  }[];
};

/** Every decided Design Decision of a document's sections, in document order. */
export function decidedDecisions(sections: SectionLike[]): Decision[] {
  return sections
    .filter((s) => s.id === "design-decisions")
    .flatMap((s) => s.blocks)
    .filter((b) => b.fields?.state === "decided")
    .map((b) => ({
      id: b.label,
      blockId: b.block_id,
      question: String(b.fields?.question ?? ""),
      choice: String(b.fields?.choice ?? ""),
      rationale: String(b.fields?.rationale ?? ""),
      fromParent: false,
    }));
}

// A parent passage of an item reads `DD-X-NN — question: …; state: …; choice: …` (the API's
// `_item_text`); it is split at the decision's own field names only.
const PASSAGE_FIELD =
  /(?:^|; )(question|state|alternatives|choice|rationale): /;

function passageDecision(passage: {
  block_id: string;
  text: string;
}): Decision | null {
  const head = /^(DD-[A-Za-z0-9]+-\d+) — ([\s\S]*)$/.exec(passage.text);
  if (!head) return null;
  const parts = head[2].split(PASSAGE_FIELD);
  const fields: Record<string, string> = {};
  for (let i = 1; i + 1 < parts.length; i += 2) fields[parts[i]] = parts[i + 1];
  if (fields.state !== "decided") return null;
  return {
    id: head[1],
    blockId: passage.block_id,
    question: fields.question ?? "",
    choice: fields.choice ?? "",
    rationale: fields.rationale ?? "",
    fromParent: true,
  };
}

/** The parent TDD's decided decisions that a low-level TDD cites: those in its `follows`
 * fields and those whose id its text names (§3.2). Their text is the parent revision the
 * child is built against (`parent_passages`). */
export function citedParentDecisions(
  sections: SectionLike[],
  passages: { block_id: string; text: string }[],
): Decision[] {
  const cited = new Set<string>();
  for (const b of sections.flatMap((s) => s.blocks)) {
    for (const id of [b.fields?.follows ?? []].flat()) cited.add(String(id));
    const text = `${b.markdown ?? ""} ${JSON.stringify(b.fields ?? {})}`;
    for (const m of text.matchAll(DECISION_ID)) cited.add(m[0]);
  }
  return passages
    .map(passageDecision)
    .filter((d): d is Decision => d !== null && cited.has(d.id));
}

const CLARIFICATION_ORIGIN: Record<string, [OriginKind, string]> = {
  owner: ["answer", "answered by the owner"],
  call: ["agent-call", "agent's call, kept by the owner"],
  fact: ["never-asked", "a fact from a source; never asked"],
};

/** The clarifications of a document as decisions to check (plan-clarifications §3): the
 * decisions of a plan are the owner's answers and the calls that the owner kept. The origin
 * comes from the entry's `source`. [] for a document with no such section. */
export function clarificationDecisions(
  sections: SectionLike[],
): DecisionWithOrigin[] {
  return sections
    .filter((s) => s.id === "clarifications")
    .flatMap((s) => s.blocks)
    .map((b): DecisionWithOrigin => {
      const [origin, originText] =
        CLARIFICATION_ORIGIN[String(b.fields?.source)] ??
        CLARIFICATION_ORIGIN.fact;
      return {
        id: b.label,
        blockId: b.block_id,
        sectionId: "clarifications",
        question: String(b.fields?.question ?? ""),
        choice: String(b.fields?.answer ?? ""),
        rationale: "",
        fromParent: false,
        origin,
        originText,
        answer: null,
      };
    });
}

/** Decisions sorted never-asked first, then the agent's calls, then answers (§3.2); stable
 * within each origin. */
export function sortByOrigin<T extends { origin: OriginKind }>(rows: T[]): T[] {
  return [...rows].sort(
    (a, b) => ORDER.indexOf(a.origin) - ORDER.indexOf(b.origin),
  );
}

/** Each decision with its origin, by the first rule that matches (§3.2):
 * 1. an 8-hex token of the rationale is the id prefix of a question item: an answer, by the
 *    last human who replied (else the last reply), with the first sentence of that reply;
 * 2. the rationale says "agent's call": kept by the actor of the newest accepted list
 *    "The agent's calls" (its state reason "accepted by <actor>");
 * 3. anything else: decided by the design, never asked.
 * `items` are the items of the document the decisions belong to. Sorted by `sortByOrigin`. */
export function decisionOrigins(
  decisions: Decision[],
  items: ViewItem[],
): DecisionWithOrigin[] {
  const questions = new Map(
    items
      .filter((i) => i.kind === "question")
      .map((i) => [i.id.slice(0, 8).toLowerCase(), i]),
  );
  const kept = items
    .filter((i) => i.item_class === "agent-calls" && i.state === "accepted")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
  const keeper = kept?.reason?.replace(/^accepted by /, "") ?? null;
  return sortByOrigin(
    decisions.map((d): DecisionWithOrigin => {
      const asked = [...d.rationale.matchAll(HEX8)]
        .map((m) => questions.get(m[0].toLowerCase()))
        .find((q) => q !== undefined);
      if (asked) {
        // Entry 0 is the question itself; the replies follow it.
        const replies = asked.reply_authors
          .map((author, n) => ({ author, n }))
          .slice(1);
        const by =
          replies.filter((r) => r.author.startsWith("human:")).at(-1) ??
          replies.at(-1);
        return {
          ...d,
          origin: "answer",
          originText: by ? `answered by ${by.author}` : "answered",
          answer: by ? firstSentence(asked.replies[by.n] ?? "") : null,
        };
      }
      if (AGENT_CALL.test(d.rationale))
        return {
          ...d,
          origin: "agent-call",
          originText: keeper
            ? `agent's call, kept by ${keeper}`
            : "agent's call",
          answer: null,
        };
      return {
        ...d,
        origin: "never-asked",
        originText: "decided by the design; never asked",
        answer: null,
      };
    }),
  );
}

export type CoverageRow = { id: string; name: string; claimedBy: string[] };
export type CoverageGroup = {
  section: string;
  total: number;
  named: number;
  rows: CoverageRow[];
};

const NAME_MAX = 100;

/** The coverage of a document, one group for each section of the parent, in the order of
 * `coverage`: how many targets an item names, and one short row for each target (its id,
 * the value of its first field cut at 100 characters, and what names it). The rows that
 * nothing names come first. */
export function coverageGroups(
  coverage: {
    section: string;
    target_id: string;
    target_text: string;
    claimed_by: string[];
  }[],
): CoverageGroup[] {
  const groups = new Map<string, CoverageRow[]>();
  for (const c of coverage) {
    // `target_text` reads `field: value; field: value` (the API's `_item_text`), in the
    // stored order: the name or the title when it has one, else its first field.
    const named = /(?:^|; )(?:name|title): ([^;]*)/.exec(c.target_text)?.[1];
    const first =
      named ?? c.target_text.replace(/^[A-Za-z_]+: /, "").split("; ")[0];
    const name =
      first.length > NAME_MAX ? `${first.slice(0, NAME_MAX)}…` : first;
    const rows = groups.get(c.section) ?? [];
    rows.push({ id: c.target_id, name, claimedBy: c.claimed_by });
    groups.set(c.section, rows);
  }
  return [...groups].map(([section, rows]) => ({
    section,
    total: rows.length,
    named: rows.filter((r) => r.claimedBy.length > 0).length,
    rows: [
      ...rows.filter((r) => r.claimedBy.length === 0),
      ...rows.filter((r) => r.claimedBy.length > 0),
    ],
  }));
}

/** The parts of an item's text that the executor pass wrote: "[plannable] <question and
 * reason> Proposed call: <call>", then a line "Home: design" or "Home: plan". An item with
 * no such part gives its whole text as the question. */
export function questionParts(text: string): {
  question: string;
  call: string | null;
  home: string | null;
} {
  const home = /\n\s*Home: (design|plan)\s*$/.exec(text);
  const body = (home ? text.slice(0, home.index) : text)
    .replace(/^\[plannable\]\s*/, "")
    .trim();
  const at = body.indexOf(" Proposed call: ");
  return {
    question: at === -1 ? body : body.slice(0, at).trim(),
    call: at === -1 ? null : body.slice(at + " Proposed call: ".length).trim(),
    home: home ? home[1] : null,
  };
}

/** The id of the first blocking question of `items` (the lines of "Waiting on you", in
 * their order), or null: the page opens that one line when it opens. */
export function firstToAnswer(items: ViewItem[]): string | null {
  return (
    items.find((i) => i.kind === "question" && i.severity === "blocking")?.id ??
    null
  );
}
