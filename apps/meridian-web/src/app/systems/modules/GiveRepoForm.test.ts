import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GiveRepoForm } from "./GiveRepoForm";

const html = (planned_repo: string | null) =>
  renderToStaticMarkup(
    GiveRepoForm({
      name: "Checkout",
      plannedRepo: planned_repo,
      repos: [
        { id: "r1", name: "meridian" },
        { id: "r2", name: "shop" },
      ],
      busy: false,
      error: "",
      onSubmit: () => {},
      onCancel: () => {},
    }),
  );

describe("GiveRepoForm", () => {
  it("lists the repo with the planned name first, with a label", () => {
    const out = html("shop");
    expect(out).toContain("Give Checkout its repo");
    expect(out.indexOf(">shop</option>")).toBeLessThan(
      out.indexOf(">meridian</option>"),
    );
    expect(out).toContain('<option value="r2" selected="">shop</option>');
    expect(out).toMatch(
      /<label class="row-label" for="[^"]+-repo_id">Repo<\/label>/,
    );
  });

  it("says where to add a missing repo", () => {
    expect(html(null)).toContain(
      '<p class="hint">No repo for it yet? Add it in the <a href="/systems/repos">Repos view</a>, then come back.</p>',
    );
  });
});
