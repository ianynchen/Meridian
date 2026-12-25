import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const startTelemetry = vi.fn();
const sdkLoads = vi.fn();
let sdkFails = false;
vi.mock("./telemetry-sdk", () => {
  sdkLoads();
  if (sdkFails) throw new Error("no sdk");
  return { startTelemetry };
});

const order: string[] = [];
let telemetryAnswer: () => Promise<Response>;
const platformFetch = vi.fn(async (input: RequestInfo | URL) => {
  const url = String(input);
  order.push(url.endsWith("/telemetry") ? "probe" : "call");
  if (url.endsWith("/telemetry")) return telemetryAnswer();
  return new Response("{}", {
    headers: { "content-type": "application/json" },
  });
});

async function load() {
  vi.resetModules();
  const { createApi } = await import("./generated/client");
  const { telemetryReady } = await import("./telemetry");
  return { createApi, telemetryReady };
}

const answer =
  (status: number, body: unknown = {}) =>
  () =>
    Promise.resolve(new Response(JSON.stringify(body), { status }));

beforeEach(() => {
  order.length = 0;
  startTelemetry.mockReset().mockImplementation(() => order.push("start"));
  sdkLoads.mockReset();
  sdkFails = false;
  platformFetch.mockClear();
  vi.stubGlobal("window", {});
  vi.stubGlobal("fetch", platformFetch);
});
afterEach(() => vi.unstubAllGlobals());

const apiCalls = () => order.filter((o) => o === "call").length;

describe("telemetryReady", () => {
  it("resolves at once outside a browser, with no request", async () => {
    vi.unstubAllGlobals();
    vi.stubGlobal("fetch", platformFetch);
    const { telemetryReady } = await load();
    await telemetryReady();
    expect(platformFetch).not.toHaveBeenCalled();
  });

  it.each([
    ["off", answer(200, { on: false })],
    ["404, as an API without the route", answer(404)],
    ["a failed probe", () => Promise.reject(new TypeError("down"))],
  ])("%s: the API call goes out and the SDK is not imported", async (_n, a) => {
    telemetryAnswer = a;
    const { createApi } = await load();
    await createApi().GET("/settings");
    expect(apiCalls()).toBe(1);
    expect(sdkLoads).not.toHaveBeenCalled();
  });

  it("a failed load of the SDK does not stop the API call", async () => {
    telemetryAnswer = answer(200, { on: true });
    sdkFails = true;
    const { createApi } = await load();
    await createApi().GET("/settings");
    expect(apiCalls()).toBe(1);
  });

  it("on: the SDK starts before the first call, once for many calls", async () => {
    telemetryAnswer = answer(200, { on: true });
    const { createApi } = await load();
    await Promise.all([
      createApi().GET("/settings"),
      createApi().GET("/settings"),
      createApi().GET("/settings"),
    ]);
    await createApi().GET("/settings");
    expect(startTelemetry).toHaveBeenCalledTimes(1);
    expect(order.slice(0, 3)).toEqual(["probe", "start", "call"]);
    expect(order.filter((o) => o === "probe")).toHaveLength(1);
  });

  it("createApi(fetchImpl) uses fetchImpl directly", async () => {
    telemetryAnswer = answer(200, { on: true });
    const mine = vi.fn(async () => new Response("{}"));
    const { createApi } = await load();
    await createApi(mine as unknown as typeof fetch).GET("/settings");
    expect(mine).toHaveBeenCalledTimes(1);
    expect(platformFetch).not.toHaveBeenCalled();
  });
});
