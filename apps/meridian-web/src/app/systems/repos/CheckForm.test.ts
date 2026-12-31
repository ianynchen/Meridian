import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { CheckForm } from "./CheckForm";

type Repo = components["schemas"]["RepoOut"];

const PROPOSED = "docker compose up --build --wait";

const repo = (r: Partial<Repo>) =>
  ({
    name: "shop",
    check_command: "make check",
    check_confirmed_at: "2026-12-30T10:00:00Z",
    has_ci: false,
    start_command: "make start",
    check_proposed: { command: "make check", start_command: PROPOSED },
    check: { state: "confirmed", other: false, start_other: true },
    ...r,
  }) as Repo;

// it has no hook of its own, so the call gives the form with its props
const form = (r: Repo, onConfirm: (b: unknown) => void = () => {}) =>
  CheckForm({ repo: r, busy: false, error: "", onConfirm, onCancel: () => {} });
const html = (r: Repo) => renderToStaticMarkup(form(r));
const count = (text: string, part: string) => text.split(part).length - 1;

describe("CheckForm", () => {
  it("holds the present start command, and sends it with each confirmation", () => {
    let sent: unknown;
    const { fields, onSubmit } = form(repo({}), (b) => {
      sent = b;
    }).props;
    // the owner changes only the check command: a start command that is not sent is cleared
    const values = Object.fromEntries(
      fields.map((f: { name: string; value: string }) => [f.name, f.value]),
    );
    onSubmit({ ...values, command: "make all" });
    expect(sent).toEqual({
      command: "make all",
      has_ci: false,
      start_command: "make start",
    });
    onSubmit({ ...values, start_command: "" });
    expect(sent).toMatchObject({ start_command: null });
  });

  it("gives the start command that the last scan proposes, under its field", () => {
    const page = html(repo({}));
    expect(page).toContain("Start command (optional)");
    expect(page).toContain(
      "One line that starts the app, waits until it answers, and ends. Meridian runs it on main after each wave.",
    );
    expect(count(page, "The last scan proposes:")).toBe(1);
    expect(page.indexOf(PROPOSED)).toBeGreaterThan(page.indexOf("make start"));
    expect(html(repo({ start_command: null }))).toContain(PROPOSED);
  });

  it("fills the field from the proposal at the first confirmation, and says it once", () => {
    const page = html(
      repo({
        check_command: null,
        check_confirmed_at: null,
        start_command: null,
        check: {
          state: "to confirm",
          other: false,
          start_other: true,
        } as never,
      }),
    );
    expect(count(page, PROPOSED)).toBe(1);
    expect(page).toContain(`${PROPOSED}</textarea>`);
    expect(page).not.toContain("The last scan proposes:");
  });

  it("names the reasons by what the proposal has", () => {
    const why = ["ci.yml"];
    const page = (p: object) =>
      html(repo({ check_proposed: { command: "make check", why, ...p } }));
    expect(page({ start_command: PROPOSED })).toContain("Why these commands");
    expect(page({ start_command: "" })).toContain("Why this command");
  });

  it("has each proposal under its own field when both differ", () => {
    const page = html(
      repo({
        check_proposed: { command: "make other", start_command: PROPOSED },
        check: { state: "confirmed", other: true, start_other: true } as never,
      }),
    );
    const at = ["make other", "This repo has CI", "Start command (", PROPOSED];
    const found = at.map((t) => page.indexOf(t));
    expect(found).toEqual([...found].sort((a, b) => a - b));
    expect(count(page, "The last scan proposes:")).toBe(2);
  });
});
