import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { RepoTable } from "./RepoTable";

type Repo = components["schemas"]["RepoOut"];

const LINE = "The last scan proposes to start the app with:";
const html = (r: Partial<Repo>) =>
  renderToStaticMarkup(
    createElement(RepoTable, {
      repos: [
        {
          id: "r",
          name: "shop",
          url: "git@h:o/shop.git",
          branch: "main",
          documents: [],
          nothing_read: null,
          install_error: null,
          enrich: null,
          tag: { kind: "ok", text: "current", why: null },
          check_command: "make check",
          check_confirmed_at: "2026-12-30T10:00:00Z",
          start_command: null,
          check_proposed: { command: "make check", start_command: "make up" },
          check: {
            state: "confirmed",
            tag: { kind: "ok", text: "check command confirmed", why: null },
            other: false,
            start_other: true,
          },
          ...r,
        } as unknown as Repo,
      ],
      busy: false,
      onEdit: () => {},
      onRemove: () => {},
      onCheck: () => {},
    }),
  );

describe("RepoTable", () => {
  it("shows the start command that the last scan proposes for a confirmed repo", () => {
    expect(html({})).toContain(
      `<span class="why">${LINE} <code>make up</code></span>`,
    );
  });

  it("shows none before the first confirmation: the form holds it", () => {
    expect(html({ check_confirmed_at: null })).not.toContain(LINE);
  });
});
