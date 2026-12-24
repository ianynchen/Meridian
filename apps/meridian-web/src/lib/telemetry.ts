/**
 * Starts the OpenTelemetry browser SDK when the API says telemetry is on.
 * `createApi` waits for `telemetryReady()` before its first call, because the
 * SDK replaces `globalThis.fetch` and must do so before that call goes out.
 */
import { apiBaseUrl } from "./generated/client";

let ready: Promise<void> | undefined;

/** One promise for each page load. It never rejects: any failure means "off". */
export function telemetryReady(): Promise<void> {
  if (typeof window === "undefined") return Promise.resolve();
  ready ??= start();
  return ready;
}

async function start(): Promise<void> {
  try {
    const apiUrl = apiBaseUrl();
    // The platform fetch, not `createApi`: that would wait for this promise.
    const res = await fetch(`${apiUrl}/telemetry`, {
      signal: AbortSignal.timeout(2000),
    });
    if (!res.ok || (await res.json()).on !== true) return;
    (await import("./telemetry-sdk")).startTelemetry(apiUrl);
  } catch {
    // Off, or a broken SDK: the portal works as before.
  }
}
