import { beforeEach, describe, expect, it, vi } from "vitest";

const startBrowserSdk = vi.fn();
vi.mock("@opentelemetry/browser-sdk", () => ({ startBrowserSdk }));

async function config(path = "/documents/abc") {
  vi.stubGlobal("window", { location: { pathname: path } });
  const { startTelemetry } = await import("./telemetry-sdk");
  startTelemetry("http://meridian.test");
  return startBrowserSdk.mock.calls[0][0];
}

function emit(
  cfg: { logs: { processors: { onEmit: (r: unknown) => void }[] } },
  attributes: object,
) {
  const set = vi.fn();
  cfg.logs.processors[0].onEmit({ attributes, setAttribute: set });
  return set;
}

beforeEach(() => startBrowserSdk.mockReset());

describe("startTelemetry", () => {
  it("sends traces and logs to the relay of the API", async () => {
    const cfg = await config();
    expect(cfg.serviceName).toBe("meridian-web");
    expect(cfg.traces.exportConfig.url).toBe(
      "http://meridian.test/telemetry/v1/traces",
    );
    expect(cfg.logs.exportConfig.url).toBe(
      "http://meridian.test/telemetry/v1/logs",
    );
  });

  it("puts the pattern of the navigation on an event, else that of the loaded page", async () => {
    const cfg = await config("/documents/abc");
    expect(
      emit(cfg, { "browser.web_vital.navigation_url": "/settings" }),
    ).toHaveBeenCalledWith("meridian.page", "/settings");
    expect(emit(cfg, {})).toHaveBeenCalledWith(
      "meridian.page",
      "/documents/[id]",
    );
  });

  it("traces the calls to the API, not the relay or the prefetches", async () => {
    const cfg = await config();
    const [, fetches, vitals] = cfg.instrumentations.map(
      (i: { _config: unknown }) => i._config,
    );
    const hit = (patterns: RegExp[], url: string) =>
      patterns.some((p) => p.test(url));
    const api = "http://meridian.test";
    expect(
      hit(fetches.propagateTraceHeaderCorsUrls, `${api}/documents/abc`),
    ).toBe(true);
    expect(
      hit(fetches.propagateTraceHeaderCorsUrls, "http://other.test/x"),
    ).toBe(false);
    expect(hit(fetches.ignoreUrls, `${api}/telemetry/v1/traces`)).toBe(true);
    expect(hit(fetches.ignoreUrls, "/settings?_rsc=1x")).toBe(true);
    expect(hit(fetches.ignoreUrls, `${api}/documents/abc`)).toBe(false);

    const setAttribute = vi.fn();
    fetches.requestHook({ setAttribute });
    expect(setAttribute).toHaveBeenCalledWith(
      "meridian.page",
      "/documents/[id]",
    );
    expect(vitals.sanitizeUrl("http://portal.test/documents/abc?x=1")).toBe(
      "/documents/[id]",
    );
  });
});
