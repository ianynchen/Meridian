import { describe, expect, it } from "vitest";
import {
  agreementText,
  answerText,
  change,
  excerpt,
  formText,
  fullNote,
  isEmpty,
  itemHref,
  notSure,
  promptDetail,
  promptText,
  type Quality,
  type Result,
  resultName,
  resultsOf,
  typeLabel,
  usefulText,
  viewOf,
  viewQuery,
} from "./reviewQuality";

const result = (over: Partial<Result> = {}): Result => ({
  id: "r1",
  view: "raised",
  document_id: "frd1",
  title: "Shop checkout",
  thread_id: "t1",
  thread_document_id: "prd1",
  note: "Who may pay?",
  topic: "",
  reason: "",
  quote: "",
  need: "decision",
  document: "prd",
  form: "good",
  missed: null,
  threads: [],
  sure: true,
  corrected: null,
  ...over,
});
const missed = (word: string, over: Partial<Result> = {}) =>
  result({
    view: "missed",
    need: null,
    document: null,
    form: null,
    missed: word,
    ...over,
  });

describe("answerText", () => {
  const text = (need: string, document: string, form: string) =>
    answerText({ need, document, form });
  it.each([
    [
      "decision",
      "prd",
      "good",
      "A decision is needed in the PRD. Raised in a good way.",
    ],
    [
      "decision",
      "frd",
      "wrong-document",
      "A decision is needed in the FRD. Raised in the wrong document.",
    ],
    [
      "correction",
      "low-level-tdd",
      "question-for-a-correction",
      "A correction is needed in the low-level TDD. A question where a correction is enough.",
    ],
    [
      "decision",
      "plan",
      "wrong-person",
      "A decision is needed in the plan. A question for the wrong person.",
    ],
    [
      "decision",
      "tdd",
      "no-options",
      "A decision is needed in the TDD. A question with no options.",
    ],
  ])("%s, %s, %s", (need, document, form, words) =>
    expect(text(need, document, form)).toBe(words),
  );
  it("names no document and no fault when nothing is needed or decided", () => {
    expect(text("nothing", "prd", "no-options")).toBe("Nothing is needed.");
    expect(text("not-decided", "prd", "good")).toBe(
      "It is not clear what is needed.",
    );
  });
  it.each([
    ["missed", "The review missed it."],
    ["came-later", "The problem came later."],
    ["nothing", "It is not a problem, or it was already raised."],
  ])("a missed result: %s", (word, words) =>
    expect(answerText({ missed: word })).toBe(words),
  );
});

describe("the counts", () => {
  it("has a percentage only when the API gives one", () => {
    expect(usefulText(15, 75)).toBe("15 (75%)");
    expect(usefulText(9, null)).toBe("9 (too few items for a percentage)");
  });
  it("says how often the owner and the agent agree", () => {
    expect(agreementText({ corrections: 8, same: 7 })).toBe(
      "You and the agent agree on 7 of 8.",
    );
    expect(agreementText({ corrections: 0, same: 0 })).toBe("");
  });
});

describe("resultsOf", () => {
  const rows = [
    result({ id: "useful" }),
    result({ id: "document", form: "wrong-document" }),
    result({ id: "correction", form: "question-for-a-correction" }),
    result({ id: "person", form: "wrong-person" }),
    result({ id: "nothing", need: "nothing", form: "no-options" }),
    result({ id: "undecided", need: "not-decided", form: "no-options" }),
    missed("missed", { id: "missed" }),
    missed("came-later", { id: "later" }),
    result({
      id: "corrected",
      corrected: { need: "decision", document: "prd", form: "no-options" },
    }),
  ];
  const ids = (filter: Parameters<typeof resultsOf>[1]) =>
    resultsOf(rows, filter).map((r) => r.id);
  it("keeps the results that the count of the table has", () => {
    expect(ids("all")).toHaveLength(9);
    expect(ids("useful")).toEqual(["useful"]);
    expect(ids("wrong_document")).toEqual(["document"]);
    expect(ids("bad_question")).toEqual(["correction", "person", "corrected"]);
    expect(ids("nothing")).toEqual(["nothing"]);
    expect(ids("missed")).toEqual(["missed"]);
    expect(ids("not-clear")).toEqual(["undecided"]);
  });
  it("shows the items of one form by the owner's answer, where something is needed", () =>
    expect(ids("no-options")).toEqual(["corrected"]));
});

describe("notSure", () => {
  it("has the results that nobody answered; {} is an answer", () =>
    expect(
      notSure([
        result({ id: "sure" }),
        result({ id: "open", sure: false }),
        result({ id: "right", sure: false, corrected: {} }),
      ]).map((r) => r.id),
    ).toEqual(["open"]));
});

describe("change", () => {
  const r = result({ form: "no-options" });
  it("sends the three answers of an item", () =>
    expect(
      change(r, { need: "correction", document: "frd", form: "good" }),
    ).toEqual({ need: "correction", document: "frd", form: "good" }));
  it.each(["nothing", "not-decided"])(
    "sends the agent's document and form when the need is %s",
    (need) => {
      const corrected = { need: "decision", document: "tdd", form: "good" };
      expect(
        change({ ...r, corrected }, { need, document: "frd", form: "good" }),
      ).toEqual({ need, document: "prd", form: "no-options" });
    },
  );
  it("sends the one answer of a missed result", () =>
    expect(change(missed("missed"), { missed: "came-later" })).toEqual({
      missed: "came-later",
    }));
});

describe("the view in the URL", () => {
  const view = (query: string) => viewOf(new URLSearchParams(query));
  it("comes back from its own query", () => {
    expect(viewQuery("tdd", "not-clear")).toBe("?type=tdd&filter=not-clear");
    expect(view("type=tdd&filter=not-clear")).toEqual({
      type: "tdd",
      filter: "not-clear",
    });
    expect(view("type=frd&filter=no-options").filter).toBe("no-options");
  });
  it("is PRD and All without a query, or with values that do not exist", () => {
    const start = { type: "prd", filter: "all" };
    expect(view("")).toEqual(start);
    expect(view("type=memo&filter=bad")).toEqual(start);
    expect(view("filter=good")).toEqual(start);
  });
});

describe("the texts of a result", () => {
  it("links to the item in the document that holds it", () => {
    expect(itemHref(result())).toBe("/documents/prd1#item-t1");
    expect(
      itemHref(result({ thread_id: null, thread_document_id: null })),
    ).toBe("/documents/frd1");
  });
  it("cuts a long note and leaves the evidence markers out", () => {
    expect(excerpt("One.\n\nTwo [evidence: repo:a.py:1-2].")).toBe("One. Two.");
    expect(excerpt("word ".repeat(100))).toMatch(/^word .*word…$/);
    expect(excerpt("word ".repeat(100)).length).toBeLessThanOrEqual(221);
  });
  it("names a result by its problem, else by the start of its item", () => {
    const topic = "The PRD does not say who pays.";
    expect(resultName(result({ topic }))).toBe(topic);
    expect(resultName(result())).toBe("Who may pay?");
    expect(
      resultName(result({ view: "later-text", note: null, quote: "A line" })),
    ).toBe("“A line”");
  });
  it("keeps the lines of the full item, without its evidence markers", () =>
    expect(fullNote("One [evidence: repo:a.py:1].\n\n- **Two**\n")).toBe(
      "One.\n\n- **Two**",
    ));
  it("names a type and a form at the start of a line", () => {
    expect(typeLabel("low-level-tdd")).toBe("Low-level TDD");
    expect(typeLabel("prd")).toBe("PRD");
    expect(formText("wrong-document")).toBe("Raised in the wrong document");
    expect(formText("something-new")).toBe("something-new");
  });
  it("shows the hash of two prompts with one name and different texts", () => {
    const p = {
      verb: "review",
      prompt: "review-system",
      version: 11,
      hash: "aaa111",
      declaration: 56,
      model: "opus",
    };
    const other = { ...p, hash: "bbb222", declaration: null };
    const next = { ...p, version: 12, hash: "ccc333" };
    const all = [p, other, next];
    expect(all.map((one) => promptDetail(one, all))).toEqual([
      "declaration 56, opus, text aaa111",
      "opus, text bbb222",
      "declaration 56, opus",
    ]);
    // the same text with another model: the model tells them apart
    const sonnet = { ...p, model: "sonnet" };
    expect(promptDetail(p, [p, sonnet])).toBe("declaration 56, opus");
  });
  it("names a prompt with its version, and what is not known", () => {
    const p = { verb: "review", prompt: "review-system", version: 10 };
    expect(promptText(p)).toBe("review v10");
    expect(promptText({ ...p, prompt: null, version: null })).toBe(
      "review, prompt not known",
    );
    expect(promptText({ verb: null, prompt: null, version: null })).toBe(
      "Prompt not known",
    );
  });
});

describe("isEmpty", () => {
  const none: Quality = {
    rows: [],
    prompts: [],
    most_frequent: null,
    not_asked: [],
    later_text: [],
    results: [],
    agreement: { corrections: 0, same: 0 },
    verified: false,
  };
  it("is empty only with no row and no result", () => {
    expect(isEmpty(none)).toBe(true);
    expect(isEmpty({ ...none, results: [result()] })).toBe(false);
    expect(isEmpty({ ...none, later_text: [result()] })).toBe(false);
  });
});
