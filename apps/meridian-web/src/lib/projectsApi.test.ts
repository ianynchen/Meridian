import { describe, expect, it } from "vitest";
import { newProject, systemRefusal } from "./projectsApi";

const form = (system: string, more: Record<string, string> = {}) => {
  const data = new FormData();
  const all = {
    title: "Refund page",
    prefix: "REF",
    brief_problem: "Customers phone us.",
    brief_proposal: "A form.",
    system,
    ...more,
  };
  for (const [name, value] of Object.entries(all)) data.set(name, value);
  return data;
};

describe("newProject", () => {
  it("sends one choice for the system, or none", () => {
    const brief = {
      title: "Refund page",
      prefix: "REF",
      brief_problem: "Customers phone us.",
      brief_proposal: "A form.",
      sources: [],
    };
    expect(newProject(form(""))).toEqual(brief);
    expect(newProject(form("new", { new_system: " Order Tracker " }))).toEqual({
      ...brief,
      new_system: "Order Tracker",
    });
  });
  it("sends no new system after the owner selects one that exists", () => {
    const body = newProject(form("s1", { new_system: "Order Tracker" }));
    expect(body.system_id).toBe("s1");
    expect(body).not.toHaveProperty("new_system");
  });
});

describe("systemRefusal", () => {
  it("knows a refusal of the name from another one", () => {
    expect(systemRefusal("new", "A system named Shop exists")).toBe(true);
    expect(systemRefusal("new", "The prefix is not valid")).toBe(false);
    expect(systemRefusal("s1", "A system named Shop exists")).toBe(false);
  });
});
