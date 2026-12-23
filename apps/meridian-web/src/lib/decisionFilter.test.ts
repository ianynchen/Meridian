import { describe, expect, it } from "vitest";
import { choices, filterRows, type Row } from "./decisionFilter";

const e = (kind: "system" | "module", name: string) => ({
  id: name,
  kind,
  name,
  confirmed: true,
});
const rows: Row[] = [
  {
    decision_id: "1",
    outcome: "A",
    domain: "web",
    recorded_at: "2026-12-01T10:00:00Z",
    applies: [e("system", "api"), e("module", "worker")],
    readers: ["design", "code"],
  },
  {
    decision_id: "2",
    outcome: "B",
    domain: "data",
    recorded_at: "2026-12-01T10:00:00Z",
    applies: [e("module", "worker")],
    readers: ["design", "code"],
  },
  {
    decision_id: "3",
    outcome: "C",
    domain: "web",
    recorded_at: "2026-12-01T10:00:00Z",
    applies: [],
    readers: ["design", "code"],
  },
];
const none = { domain: "", system: "", module: "" };
const ids = (f: Partial<typeof none>) =>
  filterRows(rows, { ...none, ...f }).map((r) => r.decision_id);

describe("filterRows", () => {
  it("keeps every row for an empty filter", () =>
    expect(ids({})).toEqual(["1", "2", "3"]));
  it("filters by domain", () =>
    expect(ids({ domain: "web" })).toEqual(["1", "3"]));
  it("filters by system", () => expect(ids({ system: "api" })).toEqual(["1"]));
  it("filters by module", () =>
    expect(ids({ module: "worker" })).toEqual(["1", "2"]));
  it("combines filters", () =>
    expect(ids({ domain: "data", module: "worker" })).toEqual(["2"]));
  it("a system filter does not match a module of that name", () =>
    expect(ids({ system: "worker" })).toEqual([]));
});

describe("choices", () => {
  it("lists the domains, systems and modules the rows have", () =>
    expect(choices(rows)).toEqual({
      domains: ["data", "web"],
      systems: ["api"],
      modules: ["worker"],
    }));
});
