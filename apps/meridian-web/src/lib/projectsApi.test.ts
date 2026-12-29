import { describe, expect, it } from "vitest";
import {
  addNeed,
  chooseSystem,
  markProject,
  newProject,
  removeNeed,
  reopenProject,
  systemRefusal,
} from "./projectsApi";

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

describe("the acts on a project", () => {
  const api = (status: number, body?: unknown) => {
    const calls: string[] = [];
    const fetchImpl = (async (request: Request) => {
      const sent = await request.text();
      calls.push(`${request.method} ${new URL(request.url).pathname} ${sent}`);
      return new Response(body === undefined ? null : JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;
    return { calls, fetchImpl };
  };

  it("sends one request for each act, and gives no text when it is done", async () => {
    const { calls, fetchImpl } = api(204);
    const texts = [
      await chooseSystem("p", "s1", fetchImpl),
      await chooseSystem("p", "", fetchImpl),
      await addNeed("p", "q", fetchImpl),
      await removeNeed("p", "q", fetchImpl),
      await markProject("p", "stopped", fetchImpl),
      await reopenProject("p", fetchImpl),
    ];
    expect(texts).toEqual(["", "", "", "", "", ""]);
    expect(calls).toEqual([
      'PUT /projects/p/system {"system_id":"s1"}',
      'PUT /projects/p/system {"system_id":null}',
      'POST /projects/p/needs {"project_id":"q"}',
      "DELETE /projects/p/needs/q ",
      'POST /projects/p/mark {"mark":"stopped"}',
      "POST /projects/p/reopen ",
    ]);
  });

  it("gives the text of a refusal", async () => {
    const detail = "An agent works on this project";
    const { fetchImpl } = api(409, { detail });
    expect(await markProject("p", "done", fetchImpl)).toBe(detail);
  });
});
