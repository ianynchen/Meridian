import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { Members } from "./Members";

type Member = components["schemas"]["MemberOut"];

const member = (
  m: Partial<Member["module"]>,
  rest: Partial<Omit<Member, "module">> = {},
): Member => ({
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
  repo: { id: "r1", name: "meridian" },
  also_in: [],
  ...rest,
});

const html = (members: Member[]) =>
  renderToStaticMarkup(Members({ members, busy: false, onRemove: () => {} }));

describe("Members", () => {
  it("links each module to its row in the Modules view, with its key", () => {
    expect(html([member({})])).toContain(
      '<th scope="row"><a href="/systems/modules#module-m1">Meridian API</a> <span class="id">meridian-api</span></th>',
    );
  });

  it("gives the kind as plain text, the repo and the other systems", () => {
    const out = html([
      member(
        {},
        {
          also_in: [
            { id: "s2", name: "Shop", state: "planned" },
            { id: "s3", name: "Billing", state: "confirmed" },
          ],
        },
      ),
    ]);
    expect(out).toContain('<td data-label="Kind">service</td>');
    expect(out).toContain('<td data-label="Repo">meridian</td>');
    expect(out).toContain(
      '<td data-label="Also in">Shop <span class="sys-meta">planned</span>, Billing</td>',
    );
    expect(out).not.toContain('class="tag');
  });

  it("shows the planned repo of a planned member that has no repo", () => {
    const out = html([
      member(
        { state: "planned", repo_id: null, planned_repo: "shop" },
        { repo: null },
      ),
    ]);
    expect(out).toContain(
      '<td data-label="Repo"><span class="sys-meta">shop (new)</span></td>',
    );
  });

  it("says not known for a module with no kind", () => {
    expect(html([member({ kind: null })])).toContain(
      '<td data-label="Kind">not known</td>',
    );
  });

  it("names the module in the hidden text of Remove", () => {
    expect(html([member({})])).toContain(
      'Remove<span class="sr-only"> Meridian API</span></button>',
    );
  });
});
