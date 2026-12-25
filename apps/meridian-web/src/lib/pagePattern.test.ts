import { readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { pagePattern } from "./pagePattern";

const ID = "5f0c1f0e-8a4b-4f0e-9a52-0d9f8f3f6c11";

describe("pagePattern", () => {
  it("replaces an id with its folder name", () => {
    expect(pagePattern(`/documents/${ID}`)).toBe("/documents/[id]");
    expect(pagePattern(`/projects/${ID}/plans/work/3`)).toBe(
      "/projects/[id]/plans/work/[workOrder]",
    );
  });

  it("keeps a fixed page that sits beside an id page", () => {
    expect(pagePattern("/decisions/new")).toBe("/decisions/new");
    expect(pagePattern("/projects/new")).toBe("/projects/new");
    expect(pagePattern("/")).toBe("/");
  });

  it("ignores a trailing slash, a query and a fragment", () => {
    expect(pagePattern(`/documents/${ID}/?a=1#b`)).toBe("/documents/[id]");
  });

  it("gives other for an unknown path", () => {
    expect(pagePattern("/nope")).toBe("other");
    expect(pagePattern(`/documents/${ID}/extra`)).toBe("other");
  });

  it("knows every page of src/app", () => {
    const app = fileURLToPath(new URL("../app", import.meta.url));
    const pages: string[] = [];
    const walk = (dir: string) => {
      for (const e of readdirSync(dir, { withFileTypes: true })) {
        if (e.isDirectory()) walk(join(dir, e.name));
        else if (e.name === "page.tsx") pages.push(relative(app, dir));
      }
    };
    walk(app);
    expect(pages.length).toBeGreaterThan(10);
    for (const folder of pages) {
      const route = `/${folder.split(sep).join("/")}`.replace(/\/$/, "") || "/";
      const sample = route.replace(/\[[^\]]+\]/g, "sample");
      expect(pagePattern(sample), route).toBe(route);
    }
  });
});
