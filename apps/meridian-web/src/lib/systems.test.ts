import { describe, expect, it, vi } from "vitest";
import type { components } from "./generated/api";
import {
  checkLine,
  confirmLines,
  confirmSystem,
  displayUrl,
  exportName,
  giveRepo,
  kindChoice,
  kindSent,
  linkText,
  listTags,
  metaLine,
  modulesWaiting,
  placementLine,
  placementPolls,
  plannedLine,
  pollWhile,
  proposedCheck,
  proposedName,
  repoChoices,
  runningLine,
  scanTime,
  shortDay,
  stateTag,
} from "./systems";

type Repo = components["schemas"]["RepoOut"];
type Detail = components["schemas"]["ReposOut"];
type Overview = components["schemas"]["SystemOverviewOut"];

const repo = (r: Partial<Repo>): Repo => ({
  id: r.url ?? "r",
  name: "orders",
  url: "https://github.com/acme/orders.git",
  branch: "main",
  issues_url: null,
  check_command: null,
  check_proposed: null,
  has_ci: null,
  check_confirmed_at: null,
  start_command: null,
  main_now: "4c1e9a2",
  read_error: null,
  need: null,
  state: "current",
  tag: { kind: "ok", text: "current", why: null },
  last_ok: null,
  last: null,
  documents: [],
  install_error: null,
  enrich: null,
  nothing_read: null,
  documents_from: null,
  check: {
    state: "not set",
    tag: { kind: "you", text: "set the check command", why: null },
    other: false,
    proposing: false,
    start_other: false,
  },
  ...r,
});

const detail = (repos: Repo[]): Detail => ({
  repos,
  sextant_version: "0.3.0",
  scan_button: { on: true, why: null },
});

const shipping = repo({
  url: "https://github.com/acme/shipping.git",
  need: "main moved from 9f8e7d1 to abc1234",
  state: "needs a scan",
  tag: {
    kind: "you",
    text: "needs a scan",
    why: "main moved from 9f8e7d1 to abc1234",
  },
});
const billing = repo({
  url: "https://gitlab.com/acme/billing.git",
  need: "never scanned",
  state: "never scanned",
  tag: { kind: "none", text: "never scanned", why: null },
});

describe("stateTag", () => {
  it("is the tag the API gives, with its reason", () => {
    expect(
      stateTag(
        repo({
          state: "scanning",
          tag: { kind: "work", text: "scanning", why: "started 10:14" },
        }),
      ),
    ).toEqual({ kind: "work", text: "scanning", why: "started 10:14" });
  });

  it("says only main moved: the commits are in their own columns", () => {
    expect(stateTag(shipping)).toEqual({
      kind: "you",
      text: "needs a scan",
      why: "main moved",
    });
  });

  it("gives a Git reason as the API gives it: the core removed its prefix", () => {
    const why = "Repository not found.";
    expect(
      stateTag(
        repo({
          state: "cannot read main",
          tag: { kind: "you", text: "cannot read main", why },
        }),
      ).why,
    ).toBe(why);
  });
});

describe("checkLine and proposedCheck", () => {
  const proposed = {
    command: "uv sync --frozen && uv run pytest -q",
    has_ci: true,
    why: ["uv run pytest -q: .github/workflows/ci.yml"],
    unsure: ["The tests of one job need Postgres."],
    files_hash: "f",
  };
  const confirmed = {
    state: "confirmed" as const,
    tag: { kind: "ok" as const, text: "check command confirmed", why: null },
    other: false,
    proposing: false,
    start_other: false,
  };
  const toConfirm = {
    state: "to confirm" as const,
    tag: { kind: "you" as const, text: "confirm the check command", why: null },
    other: false,
    proposing: false,
    start_other: false,
  };

  it("is the confirmed command, with the API's tag", () => {
    const r = repo({
      check_command: proposed.command,
      check_proposed: proposed,
      check: confirmed,
    });
    expect(checkLine(r)).toEqual({
      command: proposed.command,
      tag: confirmed.tag,
      other: null,
    });
  });

  it("is the proposed command while the owner did not confirm one", () => {
    const r = repo({ check_proposed: proposed, check: toConfirm });
    expect(checkLine(r)).toEqual({
      command: proposed.command,
      tag: toConfirm.tag,
      other: null,
    });
  });

  it("has no command when the proposal failed; the tag gives the error", () => {
    const tag = {
      kind: "you" as const,
      text: "set the check command",
      why: "the agent gave no answer in time",
    };
    const r = repo({
      check_proposed: { error: tag.why, files_hash: "f" },
      check: {
        state: "not set",
        tag,
        other: false,
        proposing: false,
        start_other: false,
      },
    });
    expect(checkLine(r)).toEqual({ command: null, tag, other: null });
  });

  it("keeps the confirmed command and gives the other one that the last scan proposes", () => {
    const r = repo({
      check_command: "make check",
      check_proposed: proposed,
      check: { ...confirmed, other: true },
    });
    expect(checkLine(r)).toEqual({
      command: "make check",
      tag: confirmed.tag,
      other: proposed.command,
    });
  });

  it("offers no other command when the last scan found no check (an empty command)", () => {
    const r = repo({
      check_command: "make check",
      check_proposed: { ...proposed, command: "" },
      check: { ...confirmed, other: true },
    });
    expect(checkLine(r).other).toBeNull();
  });

  it("gives the proposal's reasons as lines, and none when there is no proposal", () => {
    expect(proposedCheck(repo({ check_proposed: proposed }))).toEqual({
      command: proposed.command,
      start: null,
      hasCi: true,
      why: proposed.why,
      unsure: proposed.unsure,
    });
    // one text is one line
    expect(
      proposedCheck(repo({ check_proposed: { why: "the Makefile" } })).why,
    ).toEqual(["the Makefile"]);
    // a line that the agent gave twice shows once
    expect(
      proposedCheck(repo({ check_proposed: { unsure: ["a", "b", "a"] } }))
        .unsure,
    ).toEqual(["a", "b"]);
    expect(proposedCheck(repo({}))).toEqual({
      command: null,
      start: null,
      hasCi: false,
      why: [],
      unsure: [],
    });
  });
});

describe("exportName", () => {
  it("is the document name with each / as -, and .md", () => {
    expect(exportName("apps/meridian-api")).toBe("apps-meridian-api.md");
    expect(exportName("orders")).toBe("orders.md");
  });
});

describe("listTags", () => {
  it("gives the API's tags in its order", () => {
    const system: Overview = {
      system: {
        id: "s",
        name: "Acme orders",
        issues_url: null,
        created_at: "2026-12-07T09:00:00Z",
        state: "confirmed",
      },
      members: [],
      planned_modules: [],
      tags: [
        { kind: "you", text: "1 repo needs a scan", why: null },
        { kind: "none", text: "1 never scanned", why: null },
      ],
    };
    expect(listTags(system)).toEqual([
      { kind: "you", text: "1 repo needs a scan" },
      { kind: "none", text: "1 never scanned" },
    ]);
  });
});

describe("confirmLines", () => {
  it("names the repos to scan with their reasons, and each repo that stays with its state", () => {
    const web = repo({
      url: "git@github.com:acme/web.git",
      main_now: null,
      state: "cannot read main",
      tag: {
        kind: "you",
        text: "cannot read main",
        why: "Repository not found.",
      },
    });
    expect(confirmLines(detail([repo({}), shipping, billing, web]))).toEqual({
      title: "Scan 2 repos now?",
      repos: [
        {
          url: "github.com/acme/shipping",
          reason: "main moved from 9f8e7d1 to abc1234",
        },
        { url: "gitlab.com/acme/billing", reason: "never scanned" },
      ],
      unchanged:
        "github.com/acme/orders is current. git@github.com:acme/web.git cannot read main (Repository not found.); it is not scanned.",
    });
  });

  it("says one repo, and no unchanged line when every repo is scanned", () => {
    expect(confirmLines(detail([billing]))).toEqual({
      title: "Scan 1 repo now?",
      repos: [{ url: "gitlab.com/acme/billing", reason: "never scanned" }],
      unchanged: null,
    });
  });
});

describe("displayUrl", () => {
  it("drops https:// and a trailing .git; an SSH URL stays as it is", () => {
    expect(displayUrl("https://github.com/acme/orders.git")).toBe(
      "github.com/acme/orders",
    );
    expect(displayUrl("https://github.com/acme/orders")).toBe(
      "github.com/acme/orders",
    );
    expect(displayUrl("git@github.com:acme/web.git")).toBe(
      "git@github.com:acme/web.git",
    );
    expect(displayUrl("ssh://git@host/acme/web.git")).toBe(
      "ssh://git@host/acme/web.git",
    );
  });
});

describe("proposedName", () => {
  it("is the last part of the URL, lower-case, without .git, as the API makes it", () => {
    expect(proposedName("git@github.com:acme/orders.git")).toBe("orders");
    expect(proposedName("https://github.com/acme/orders")).toBe("orders");
    expect(proposedName("https://github.com/acme/Orders.git")).toBe("orders");
    expect(proposedName("ssh://host/o/my_repo.v2.git")).toBe("my-repo-v2");
    expect(proposedName("https://github.com/acme/Orders.GIT")).toBe("orders");
    expect(proposedName("https://github.com/acme/orders/")).toBe("orders");
  });

  it("is empty until a URL is typed", () => {
    expect(proposedName("")).toBe("");
  });
});

describe("linkText", () => {
  it("keeps a short link whole, without https://", () => {
    expect(linkText("https://github.com/acme/orders/issues")).toBe(
      "github.com/acme/orders/issues",
    );
  });

  it("gives a long link as host, …, and its last meaningful part", () => {
    expect(linkText("https://plane.acme.dev/acme/projects/BILL/issues")).toBe(
      "plane.acme.dev/…/BILL",
    );
    expect(linkText("https://plane.acme.dev/acme/projects/BILL/issues/")).toBe(
      "plane.acme.dev/…/BILL",
    );
    expect(linkText("https://jira.acme.dev/a/b/c/PROJ")).toBe(
      "jira.acme.dev/…/PROJ",
    );
  });
});

describe("pollWhile", () => {
  it("is true while a repo is queued or scanning", () => {
    expect(pollWhile(detail([repo({}), repo({ state: "queued" })]))).toBe(true);
    expect(pollWhile(detail([repo({ state: "scanning" })]))).toBe(true);
    expect(pollWhile(detail([repo({}), shipping, billing]))).toBe(false);
    expect(pollWhile(detail([repo({ state: "failed" })]))).toBe(false);
  });

  it("is true while a check command is being proposed, even for a current repo", () => {
    const check = { ...repo({}).check, proposing: true };
    expect(pollWhile(detail([repo({ check })]))).toBe(true);
    expect(runningLine(detail([repo({ check })]))).toBeNull();
  });
});

describe("runningLine", () => {
  it("counts the repos queued or scanning, and is null when none", () => {
    expect(
      runningLine(
        detail([
          repo({ state: "scanning" }),
          repo({ state: "queued" }),
          repo({}),
        ]),
      ),
    ).toBe(
      "Scanning 2 repos, one after the other. You can leave this page; the scan goes on.",
    );
    expect(runningLine(detail([repo({ state: "scanning" })]))).toBe(
      "Scanning 1 repo. You can leave this page; the scan goes on.",
    );
    expect(runningLine(detail([repo({})]))).toBeNull();
  });
});

describe("scanTime", () => {
  it("gives the day, month and time", () => {
    const at = new Date(2026, 11, 6, 16, 40).toISOString();
    expect(scanTime(at)).toBe("6 Dec, 16:40");
  });
});

describe("modulesWaiting", () => {
  it("counts the modules whose tag waits on you, in every repo", () => {
    const tag = (kind: "you" | "ok") => ({
      tag: { kind, text: "t", why: null },
    });
    const groups = [
      { modules: [tag("you"), tag("ok")] },
      { modules: [tag("you")] },
    ];
    expect(modulesWaiting(groups)).toBe(2);
    expect(modulesWaiting([])).toBe(0);
  });
});

describe("kindChoice", () => {
  const module = (
    kind: "service" | "library" | null,
    kind_source: "scan" | "person" | null,
    scan_kind: "service" | "library" | null,
  ) => ({ kind, kind_source, scan_kind });
  const values = (c: ReturnType<typeof kindChoice>) =>
    c.options.map((o) => o.label);

  it("selects the scan's kind when the kind is from the scan", () => {
    const c = kindChoice(module("library", "scan", "library"));
    expect(values(c)).toEqual([
      "service",
      "library",
      "as the scan says (library)",
    ]);
    expect(kindSent(c.selected)).toBeNull();
  });

  it("selects the person's kind, with the scan's kind as a choice", () => {
    const c = kindChoice(module("service", "person", "library"));
    expect(values(c)).toEqual([
      "service",
      "library",
      "as the scan says (library)",
    ]);
    expect(kindSent(c.selected)).toBe("service");
  });

  it("offers no scan choice when the scan gave no kind", () => {
    const c = kindChoice(module("library", "person", null));
    expect(values(c)).toEqual(["service", "library"]);
    expect(kindSent(c.selected)).toBe("library");
  });

  it("keeps a kind not known yet as it is", () => {
    const c = kindChoice(module(null, null, null));
    expect(values(c)).toEqual(["not known yet", "service", "library"]);
    expect(c.selected).toBe(c.options[0].value);
    expect(kindSent(c.selected)).toBeNull();
  });
});

describe("metaLine", () => {
  const member = (name: string, repo: string) => ({
    module: { name },
    repo: { id: repo, name: repo },
  });
  const line = (members: ReturnType<typeof member>[]) =>
    metaLine({ members } as unknown as Overview);

  it("says no modules yet when the system has none", () => {
    expect(line([])).toBe("No modules yet");
  });

  it("says one module in one repo", () => {
    expect(line([member("Billing", "billing")])).toBe(
      "1 module in 1 repo: Billing",
    );
  });

  it("counts the modules and their distinct repos, names in the API's order", () => {
    expect(
      line([
        member("Binnacle", "binnacle"),
        member("Meridian API", "meridian"),
        member("Meridian CLI", "meridian"),
        member("Meridian core", "meridian"),
        member("Meridian web", "meridian"),
        member("Auth library", "shared-libs"),
      ]),
    ).toBe(
      "6 modules in 3 repos: Binnacle, Meridian API, Meridian CLI, Meridian core, Meridian web, Auth library",
    );
    expect(line([member("API", "meridian"), member("CLI", "meridian")])).toBe(
      "2 modules in 1 repo: API, CLI",
    );
  });
});

describe("plannedLine", () => {
  it("is empty for none, and names one or more planned modules", () => {
    expect(plannedLine([])).toBe("");
    expect(plannedLine(["a"])).toBe("1 planned module: a.");
    expect(plannedLine(["a", "b"])).toBe("2 planned modules: a, b.");
  });
});

describe("placementLine", () => {
  const p = (
    state: "none" | "waiting" | "done",
    error: string | null,
    entries: number,
  ) => placementLine({ state, error, entries });

  it("says what Meridian does while it waits, and what failed", () => {
    expect(p("waiting", null, 0)).toBe(
      "Systems: Meridian adds the planned system and modules…",
    );
    expect(p("waiting", "no database", 0)).toBe(
      "Systems: Meridian could not add the planned entries (no database). It tries again.",
    );
  });

  it("counts the planned entries that wait; no line for none", () => {
    expect(p("done", null, 3)).toBe(
      "Systems: Meridian made 3 planned entries in Systems",
    );
    expect(p("done", null, 1)).toBe(
      "Systems: Meridian made 1 planned entry in Systems",
    );
    expect(p("done", null, 0)).toBe("");
    expect(p("none", null, 0)).toBe("");
  });
});

describe("shortDay", () => {
  it("is the day and the month, as the API writes them", () => {
    expect(shortDay(new Date(2026, 11, 19, 16, 40).toISOString())).toBe(
      "19 Dec",
    );
  });
});

describe("repoChoices", () => {
  const r = (name: string) => ({ id: name, name });
  it("puts the repo with the planned name first", () => {
    expect(
      repoChoices([r("a"), r("shop"), r("b")], "shop").map((o) => o.value),
    ).toEqual(["shop", "a", "b"]);
    expect(repoChoices([r("a"), r("b")], "shop").map((o) => o.value)).toEqual([
      "a",
      "b",
    ]);
    expect(repoChoices([r("a")], null).map((o) => o.label)).toEqual(["a"]);
  });
});

describe("the requests of the planned entries", () => {
  const fake = () => {
    const call = vi.fn(async (..._a: unknown[]) => ({
      data: {},
      response: { ok: true },
    }));
    return {
      call,
      api: { POST: call, PUT: call } as unknown as Parameters<
        typeof confirmSystem
      >[0],
    };
  };

  it("confirmSystem posts to the confirm of the system", async () => {
    const { api, call } = fake();
    await confirmSystem(api, "s1");
    expect(call).toHaveBeenCalledWith("/systems/{system_id}/confirm", {
      params: { path: { system_id: "s1" } },
    });
  });

  it("giveRepo puts the repo id to the repo of the module", async () => {
    const { api, call } = fake();
    await giveRepo(api, "m1", "r1");
    expect(call).toHaveBeenCalledWith("/modules/{module_id}/repo", {
      params: { path: { module_id: "m1" } },
      body: { repo_id: "r1" },
    });
  });
});

describe("placementPolls", () => {
  it("polls while the state is not known and while it is waiting", () => {
    expect(placementPolls(null)).toBe(true);
    expect(placementPolls({ state: "waiting", error: null, entries: 0 })).toBe(
      true,
    );
    expect(placementPolls({ state: "done", error: null, entries: 1 })).toBe(
      false,
    );
    expect(placementPolls({ state: "none", error: null, entries: 0 })).toBe(
      false,
    );
  });
});
