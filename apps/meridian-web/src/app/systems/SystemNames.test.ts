import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GoesInto } from "./GoesInto";
import { SystemNames } from "./SystemNames";

const shop = { id: "s1", name: "Shop", state: "planned" } as const;
const core = { id: "s2", name: "Core", state: "confirmed" } as const;

describe("SystemNames", () => {
  it("shows planned after the name of a planned system only", () => {
    expect(renderToStaticMarkup(SystemNames({ systems: [shop, core] }))).toBe(
      'Shop <span class="sys-meta">planned</span>, Core',
    );
  });
});

describe("GoesInto", () => {
  it("names the system, with planned for a planned one", () => {
    expect(renderToStaticMarkup(GoesInto({ system: shop }))).toBe(
      '<div><p class="hint">It goes into Shop <span class="sys-meta">planned</span>.</p></div>',
    );
    expect(renderToStaticMarkup(GoesInto({ system: core }))).toBe(
      '<div><p class="hint">It goes into Core.</p></div>',
    );
  });

  it("is empty with no system", () => {
    expect(GoesInto({ system: null })).toBeNull();
  });
});
