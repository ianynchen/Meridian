import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  AGENT_TYPE_ORDER,
  effectMinutes,
  inEffectNote,
  LIMIT_LABELS,
  limitLabel,
  limitText,
  minutesText,
  modelOptions,
  parseCount,
  parseLimit,
  parseMinutes,
  profileOptions,
  READ_ONLY_NOTE,
  SAVED,
  sourceLabel,
  toRequest,
  typeInfo,
  verbInfo,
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
    examples_pass: true,
    owner_brief_pass: true,
    appraisal: true,
    delete_transcripts: false,
    improve_start: "manual",
    improve_after: 10,
    improve_rounds: 12,
  },
  shared_limits: {},
  profiles: [],
  types: {},
  verbs: {},
  sources: [],
  scratch_dir: "~/s",
  in_effect: {},
  verb_types: { draft: "drafter" },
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

describe("parseCount", () => {
  it.each([
    ["1", 1],
    [" 50 ", 50],
    ["0", "invalid"],
    ["51", "invalid"],
    ["", "invalid"],
    ["many", "invalid"],
    ["2.5", "invalid"],
  ])("%j", (text, want) => {
    expect(parseCount(text, 50)).toBe(want);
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
  expect(body).not.toHaveProperty("verb_types");
  expect(body.version).toBe("abc");
});

it("toRequest sends the switches of development", () => {
  const development = {
    swift_temp_folder: false,
    app_tests_outside_sandbox: true,
    local_services: true,
  };
  expect(toRequest({ ...sample, development }).development).toEqual(
    development,
  );
});

it("the texts", () => {
  expect(SAVED).toBe(
    "Saved. New runs use these settings; runs in progress keep the settings they started with. The switches for app tests and for local services also act on runs in progress.",
  );
  expect(READ_ONLY_NOTE).toBe(
    "Change these in meridian.toml, then restart meridian serve.",
  );
});

it("limitLabel gives a readable label for each limit key", () => {
  expect(limitLabel("time_cap_seconds")).toBe("Time cap (min)");
  expect(limitLabel("tool_calls")).toBe("Tool calls");
  expect(limitLabel("max_attempts")).toBe("Attempts");
  expect(Object.keys(LIMIT_LABELS)).toHaveLength(7);
  expect(limitLabel("other_key")).toBe("other_key");
});

describe("profileOptions", () => {
  it("lists the profiles", () => {
    expect(profileOptions(["a", "b"], "a")).toEqual([
      { value: "a", label: "a" },
      { value: "b", label: "b" },
    ]);
    expect(profileOptions(["a"], null)).toEqual([{ value: "a", label: "a" }]);
  });
  it("keeps a value that names no profile, marked", () => {
    expect(profileOptions(["a"], "gone")).toEqual([
      { value: "a", label: "a" },
      { value: "gone", label: "gone (not in the list)" },
    ]);
  });
});

// Owner, 2026-12-03: an agent's time cap is set in minutes; the file keeps seconds.
describe("minutes", () => {
  it("shows seconds as minutes", () => {
    expect(minutesText(1800)).toBe("30");
    expect(minutesText(90)).toBe("1.5");
    // a value that is not a whole number of minutes shows at most 2 decimals, and goes back
    // to the same seconds
    expect(minutesText(100)).toBe("1.67");
    expect(parseMinutes(minutesText(100))).toBe(100);
    expect(minutesText("none")).toBe("none");
    expect(minutesText(null)).toBe("");
    expect(minutesText(undefined)).toBe("");
  });
  it.each([
    ["", null],
    ["none", "none"],
    ["30", 1800],
    ["1.5", 90],
    ["-1", -60],
    ["abc", "invalid"],
    ["1.2.3", "invalid"],
    // a positive value that rounds to 0 seconds would be refused by the reader later
    ["0.001", "invalid"],
  ])("parseMinutes(%j)", (text, want) => {
    expect(parseMinutes(text)).toBe(want);
  });
  it("shows a value in effect in minutes", () => {
    expect(effectMinutes("1800")).toBe("30");
    expect(effectMinutes("100")).toBe("1.67");
    expect(effectMinutes("no limit")).toBe("no limit");
  });
});

// Owner, 2026-12-03: names in sentence case, and a line that says what each one does.
describe("names and help", () => {
  it("gives each agent type a name and a help line", () => {
    expect(AGENT_TYPE_ORDER).toEqual([
      "drafter",
      "designer",
      "editor",
      "reviewer",
      "recorder",
      "researcher",
      "coder",
    ]);
    for (const t of AGENT_TYPE_ORDER) {
      const info = typeInfo(t);
      expect(info.name[0]).toBe(info.name[0].toUpperCase());
      expect(info.help.length).toBeGreaterThan(0);
    }
    expect(typeInfo("recorder").name).toBe("Recorder");
  });
  it("gives a verb a sentence-case name and a help line", () => {
    expect(verbInfo("low-level-design").name).toBe("Low-level design");
    expect(verbInfo("owner_brief").name).toBe("Owner brief");
    expect(verbInfo("examples").name).toBe("Examples");
    expect(verbInfo("examples").help.length).toBeGreaterThan(0);
    expect(verbInfo("appraise").help.length).toBeGreaterThan(0);
    expect(verbInfo("match-defects").name).toBe("Match defects");
    expect(verbInfo("match-defects").help.length).toBeGreaterThan(0);
    expect(verbInfo("improve").name).toBe("Improve");
    expect(verbInfo("improve").help.length).toBeGreaterThan(0);
    expect(verbInfo("research-skip").help.length).toBeGreaterThan(0);
    expect(verbInfo("check-propose").name).toBe("Check propose");
    expect(verbInfo("check-propose").help.length).toBeGreaterThan(0);
    expect(verbInfo("system-review").help.length).toBeGreaterThan(0);
    expect(verbInfo("code").help).toContain("[development.coder]");
  });
  it("makes a readable name for a key it does not know", () => {
    expect(verbInfo("new-verb")).toEqual({ name: "New verb", help: "" });
    expect(typeInfo("new_type")).toEqual({ name: "New type", help: "" });
  });
  it("says where a value in effect comes from", () => {
    expect(sourceLabel("type reviewer")).toBe("from Reviewer");
    expect(sourceLabel("[agents]")).toBe("from All agents");
    expect(sourceLabel("default")).toBe("default");
    expect(sourceLabel("shipped")).toBe("");
    expect(sourceLabel("verb")).toBe("");
  });
});

// Owner, 2026-12-03: a field with known values is a list to choose from.
describe("modelOptions", () => {
  it("suggests the known models of the backend and the models in use", () => {
    const opts = modelOptions("claude", ["claude-opus-5-5", "my-model"]);
    expect(opts).toContain("claude-sonnet-5-5");
    expect(opts).toContain("my-model");
    expect(new Set(opts).size).toBe(opts.length);
  });
  it("suggests only the models in use for a backend it does not know", () => {
    expect(modelOptions("other", ["m"])).toEqual(["m"]);
  });
});
