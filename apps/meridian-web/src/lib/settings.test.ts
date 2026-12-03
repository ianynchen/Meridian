import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  inEffectNote,
  limitText,
  parseLimit,
  READ_ONLY_NOTE,
  SAVED,
  toRequest,
} from "./settings";

const sample: components["schemas"]["SettingsOut"] = {
  version: "abc",
  operator: "me",
  portal_origin: "http://localhost:3000",
  agents: {
    web_lookups: true,
    research_skip: "ask",
    consistency_pass: true,
    rating_pass: true,
    explain_pass: true,
    completeness_pass: true,
    owner_brief_pass: true,
    delete_transcripts: false,
  },
  shared_limits: {},
  profiles: [],
  types: {},
  verbs: {},
  sources: [],
  scratch_dir: "~/s",
  in_effect: {},
};

describe("parseLimit", () => {
  it.each([
    ["", null],
    ["none", "none"],
    ["300", 300],
    ["-1", -1],
    ["abc", "invalid"],
    ["1.5", "invalid"],
  ])("%j", (text, want) => {
    expect(parseLimit(text)).toBe(want);
  });
});

describe("limitText", () => {
  it("shows each state", () => {
    expect(limitText(null)).toBe("");
    expect(limitText(undefined)).toBe("");
    expect(limitText("none")).toBe("none");
    expect(limitText(40)).toBe("40");
  });
});

it("inEffectNote", () => {
  expect(inEffectNote({ value: "opus", source: "type reviewer" })).toBe(
    "in effect: opus (from type reviewer)",
  );
});

it("toRequest drops the read-only keys and keeps version", () => {
  const body = toRequest(sample);
  expect(body).not.toHaveProperty("operator");
  expect(body).not.toHaveProperty("portal_origin");
  expect(body).not.toHaveProperty("in_effect");
  expect(body.version).toBe("abc");
});

it("the texts", () => {
  expect(SAVED).toBe(
    "Saved. New runs use these settings; runs in progress keep the settings they started with.",
  );
  expect(READ_ONLY_NOTE).toBe(
    "Change these in meridian.toml, then restart meridian serve.",
  );
});
