import { describe, expect, it } from "vitest";
import { claimGroups, evidenceHref, STATUS_WORDS, webHref } from "./research";

const block = (label: string, subject: string) => ({
  block_id: label,
  markdown: null,
  label,
  fields: { subject, claim: "c", status: "verified" },
});

describe("claimGroups", () => {
  it("groups the claims by subject, in the order of the first claim of each", () => {
    const groups = claimGroups([
      block("RS-1", "libraries"),
      block("RS-2", "pitfalls"),
      block("RS-3", "libraries "),
    ]);
    expect(
      groups.map((g) => [g.subject, g.blocks.map((b) => b.label)]),
    ).toEqual([
      ["libraries", ["RS-1", "RS-3"]],
      ["pitfalls", ["RS-2"]],
    ]);
  });

  it("keeps a block with no subject, under an empty subject", () => {
    const narrative = {
      block_id: "n",
      markdown: "text",
      label: "",
      fields: null,
    };
    expect(claimGroups([narrative])).toEqual([
      { subject: "", blocks: [narrative] },
    ]);
  });
});

describe("evidenceHref", () => {
  it("makes the GitHub address of a code cite", () => {
    expect(
      evidenceHref(
        "github.com/example/tradewind@4c1e9aa:src/tradewind/client.py#L210-L238",
      ),
    ).toBe(
      "https://github.com/example/tradewind/blob/4c1e9aa/src/tradewind/client.py#L210-L238",
    );
  });

  it("gives null for a cite of a recorded decision and for another host", () => {
    expect(evidenceHref("binnacle:meridian:DEC-0023")).toBeNull();
    expect(evidenceHref("gitlab.com/a/b@c0ffee:x.py#L1-L2")).toBeNull();
  });
});

describe("webHref", () => {
  it("accepts only an http or https address", () => {
    expect(webHref("https://docs.python.org/3/")).toBe(
      "https://docs.python.org/3/",
    );
    expect(webHref("javascript:alert(1)")).toBeNull();
    expect(webHref("not an address")).toBeNull();
    expect(webHref("https://docs.python.org@evil.example/x")).toBeNull();
  });
});

describe("STATUS_WORDS", () => {
  it("has words for each status of a claim", () => {
    expect(Object.keys(STATUS_WORDS).sort()).toEqual([
      "cited",
      "nothing-found",
      "owner",
      "skipped",
      "verified",
    ]);
  });
});
