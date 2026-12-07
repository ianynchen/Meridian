import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  confirmLines,
  listTags,
  metaLine,
  pollWhile,
  runningLine,
  scanTime,
  stateTag,
} from "./systems";

type Repo = components["schemas"]["RepoOut"];
type Detail = components["schemas"]["SystemDetailOut"];
type Overview = components["schemas"]["SystemOverviewOut"];

const repo = (r: Partial<Repo>): Repo => ({
  id: r.url ?? "r",
  url: "github.com/acme/orders",
  branch: "main",
  issues_url: null,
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
  url: "github.com/acme/shipping",
  need: "main moved from 9f8e7d1 to abc1234",
  state: "needs a scan",
  tag: {
    kind: "you",
    text: "needs a scan",
    why: "main moved from 9f8e7d1 to abc1234",
  },
});
const billing = repo({
  url: "gitlab.com/acme/billing",
  need: "never scanned",
  state: "never scanned",
  tag: { kind: "none", text: "never scanned", why: null },
});

describe("stateTag", () => {
  it("is the tag the API gives, with its reason", () => {
    expect(stateTag(shipping)).toEqual({
      kind: "you",
      text: "needs a scan",
      why: "main moved from 9f8e7d1 to abc1234",
    });
    expect(
      stateTag(
        repo({
          state: "scanning",
          tag: { kind: "work", text: "scanning", why: "started 10:14" },
        }),
      ),
    ).toEqual({ kind: "work", text: "scanning", why: "started 10:14" });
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
  it("names the repos to scan with their reasons, and the repos that stay", () => {
    const web = repo({ url: "github.com/acme/web" });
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
        "github.com/acme/orders and github.com/acme/web stay as they are.",
    });
  });

  it("says one repo, and no unchanged line when every repo is scanned", () => {
    expect(confirmLines(detail([billing]))).toEqual({
      title: "Scan 1 repo now?",
      repos: [{ url: "gitlab.com/acme/billing", reason: "never scanned" }],
      unchanged: null,
    });
    expect(confirmLines(detail([billing, repo({})])).unchanged).toBe(
      "github.com/acme/orders stays as it is.",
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
          url: "github.com/acme/orders",
          branch: "main",
          issues_url: null,
          last_scan: null,
        },
        {
          id: "b",
          url: "github.com/acme/web",
          branch: "main",
          issues_url: null,
          last_scan: null,
        },
      ],
      tags: [],
      last_scan_at: at,
    };
    expect(metaLine(system)).toBe(
      "github.com/acme/orders · github.com/acme/web · last scan 6 Dec, 16:40",
    );
    expect(metaLine({ ...system, last_scan_at: null })).toBe(
      "github.com/acme/orders · github.com/acme/web",
    );
    expect(metaLine({ ...system, repos: [], last_scan_at: null })).toBe(
      "No repos yet",
    );
  });
});
