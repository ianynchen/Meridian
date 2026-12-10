import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  confirmLines,
  displayUrl,
  exportName,
  linkText,
  listTags,
  metaLine,
  pollWhile,
  proposedName,
  runningLine,
  scanTime,
  stateTag,
} from "./systems";

type Repo = components["schemas"]["RepoOut"];
type Detail = components["schemas"]["SystemDetailOut"];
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
  },
  ...r,
});

const detail = (repos: Repo[]): Detail => ({
  system: {
    id: "s",
    name: "Acme orders",
    issues_url: null,
    created_at: "2026-12-07T09:00:00Z",
  },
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

describe("exportName", () => {
  it("is the document name with each / as -, and .md", () => {
    expect(exportName("apps/meridian-api")).toBe("apps-meridian-api.md");
    expect(exportName("orders")).toBe("orders.md");
  });
});

describe("listTags", () => {
  it("gives the API's tags in its order", () => {
    const system: Overview = {
      ...detail([]).system,
      repos: [],
      tags: [
        { kind: "you", text: "1 repo needs a scan", why: null },
        { kind: "none", text: "1 never scanned", why: null },
      ],
      last_scan_at: null,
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

describe("scanTime and metaLine", () => {
  const at = new Date(2026, 11, 6, 16, 40).toISOString();

  it("gives the day, month and time", () => {
    expect(scanTime(at)).toBe("6 Dec, 16:40");
  });

  it("joins the repo URLs and the last scan time", () => {
    const system: Overview = {
      ...detail([]).system,
      repos: [
        {
          id: "a",
          name: "orders",
          url: "https://github.com/acme/orders.git",
          branch: "main",
          issues_url: null,
          check_command: null,
          check_proposed: null,
          has_ci: null,
          check_confirmed_at: null,
          last_scan: null,
        },
        {
          id: "b",
          name: "web",
          url: "git@github.com:acme/web.git",
          branch: "main",
          issues_url: null,
          check_command: null,
          check_proposed: null,
          has_ci: null,
          check_confirmed_at: null,
          last_scan: null,
        },
      ],
      tags: [],
      last_scan_at: at,
    };
    expect(metaLine(system)).toBe(
      "github.com/acme/orders · git@github.com:acme/web.git · last scan 6 Dec, 16:40",
    );
    expect(metaLine({ ...system, last_scan_at: null })).toBe(
      "github.com/acme/orders · git@github.com:acme/web.git",
    );
    expect(metaLine({ ...system, repos: [], last_scan_at: null })).toBe(
      "No repos yet",
    );
  });
});
