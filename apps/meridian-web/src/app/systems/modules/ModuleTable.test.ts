import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { ModuleTable } from "./ModuleTable";

type Group = components["schemas"]["RepoModulesOut"];
type View = components["schemas"]["ModuleViewOut"];

const view = (
  m: Partial<View["module"]>,
  v: Partial<Omit<View, "module">> = {},
): View => ({
  module: {
    id: "m1",
    repo_id: "r1",
    name: "Meridian API",
    key: "meridian-api",
    path: "apps/meridian-api",
    kind: "service",
    kind_source: "scan",
    scan_kind: "service",
    inbound: { rest: 41 },
    state: "confirmed",
    ...m,
  },
  kind_why: "from the scan: 41 inbound endpoints (REST)",
  tag: { kind: "ok", text: "found in the last scan", why: null },
  systems: [{ id: "s1", name: "Portolan", state: "confirmed" }],
  acts: ["edit", "retire"],
  proposed_system: null,
  ...v,
});

const group = (modules: View[], g: Partial<Group> = {}): Group => ({
  repo: {
    id: "r1",
    name: "meridian",
    url: "https://github.com/ianynchen/Meridian.git",
  },
  scanned_at: new Date(2026, 11, 19, 16, 40).toISOString(),
  commit: "dc733840aa",
  modules,
  ...g,
});

const html = (groups: Group[]) =>
  renderToStaticMarkup(ModuleTable({ groups, busy: false, onAct: () => {} }));

/** The cells of the row of module `id`. */
const row = (out: string, id: string) =>
  out.split(`<tr id="module-${id}">`)[1].split("</tr>")[0];

describe("ModuleTable", () => {
  it("heads the group with no repo as planned by a design, with no URL", () => {
    const plan = view(
      {
        id: "p1",
        repo_id: null,
        key: "",
        path: "",
        state: "planned",
        planned_repo: "shop",
        planned_by: { id: "d1", title: "Shop checkout" },
      },
      {
        acts: ["give_repo", "edit"],
        tag: { kind: "you", text: "confirm the planned module", why: "x" },
      },
    );
    const out = html([
      group([plan], { repo: null, scanned_at: null, commit: null }),
    ]);
    expect(out).toContain(
      '<tr class="wave"><th colSpan="5" scope="colgroup">No repo yet <span>planned by a design</span></th></tr>',
    );
    const cells = row(out, "p1");
    expect(cells).toContain("shop (new)");
    expect(cells).toContain(
      '<span class="sys-meta">From the TDD <a href="/documents/d1">Shop checkout</a>.</span>',
    );
    expect(cells).not.toContain(">x<");
    expect(cells).toContain("Give the repo");
  });

  it("shows planned after the name of a planned system, in the In systems cell", () => {
    const plan = view(
      {
        id: "p2",
        repo_id: null,
        state: "planned",
        planned_by: { id: "d1", title: "T" },
      },
      {
        systems: [],
        proposed_system: { id: "s2", name: "Shop", state: "planned" },
      },
    );
    const out = html([group([plan], { repo: null })]);
    expect(row(out, "p2")).toContain(
      '<td data-label="In systems">Shop <span class="sys-meta">planned</span></td>',
    );
  });

  it("heads each repo with its URL and its last scan", () => {
    const out = html([
      group([view({})]),
      group([], {
        repo: { id: "r2", name: "web", url: "git@github.com:acme/web.git" },
        scanned_at: null,
        commit: null,
      }),
    ]);
    expect(out).toContain('<table class="queue-waves">');
    expect(out).toContain(
      '<tr class="wave"><th colSpan="5" scope="colgroup">meridian <span>github.com/ianynchen/Meridian · scanned 19 Dec, 16:40 at <code>dc73384</code></span></th></tr>',
    );
    expect(out).toContain(
      "web <span>git@github.com:acme/web.git · never scanned</span>",
    );
  });

  it("shows the kind as plain text with its reason under it", () => {
    const cells = row(html([group([view({})])]), "m1");
    expect(cells).toContain(
      '<th scope="row">Meridian API <span class="id">meridian-api</span><span class="sys-meta">apps/meridian-api</span></th>',
    );
    const kind = cells.split('<td data-label="Kind">')[1].split("</td>")[0];
    expect(kind).toBe(
      'service<span class="sys-meta">from the scan: 41 inbound endpoints (REST)</span>',
    );
    expect(cells).toContain('<td data-label="In systems">Portolan</td>');
  });

  it("marks a kind that the person set", () => {
    const cells = row(
      html([
        group([
          view({ kind_source: "person", scan_kind: null }, { kind_why: "" }),
        ]),
      ]),
      "m1",
    );
    // an empty reason gives no line under the kind
    expect(cells).toContain(
      '<td data-label="Kind">service <span class="tag moved">set by you</span></td>',
    );
  });

  it("gives a module not found its tag, reason and acts in order", () => {
    const cells = row(
      html([
        group([
          view(
            { state: "not_found" },
            {
              tag: {
                kind: "you",
                text: "not found in the last scan",
                why: "Link it to a module, or retire it.",
              },
              acts: ["link", "retire"],
            },
          ),
        ]),
      ]),
      "m1",
    );
    expect(cells).toContain(
      '<span class="tag you">not found in the last scan</span><span class="sys-meta">Link it to a module, or retire it.</span>',
    );
    const link = cells.indexOf(
      'Link<span class="sr-only"> Meridian API</span></button>',
    );
    const retire = cells.indexOf(
      'Retire<span class="sr-only"> Meridian API</span></button>',
    );
    expect(link).toBeGreaterThan(-1);
    expect(retire).toBeGreaterThan(link);
    expect(cells).not.toContain("Edit");
  });

  it("leaves out the key when it is the name", () => {
    const cells = row(
      html([group([view({ name: "meridian-cli", key: "meridian-cli" })])]),
      "m1",
    );
    expect(cells).toContain(
      '<th scope="row">meridian-cli<span class="sys-meta">apps/meridian-api</span></th>',
    );
    expect(cells).not.toContain('class="id"');
  });

  it("leaves out the key of the repo root and a path that is the name", () => {
    const out = html([
      group([
        view({ id: "root", name: "binnacle", key: ".", path: "" }),
        view({
          id: "same",
          name: "apps/api",
          key: "apps/api",
          path: "apps/api",
        }),
      ]),
    ]);
    expect(row(out, "root")).not.toContain('class="id"');
    expect(row(out, "same")).not.toContain('sys-meta">apps/api');
  });
});
