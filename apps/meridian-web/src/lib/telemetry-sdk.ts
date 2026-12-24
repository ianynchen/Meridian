/**
 * The only file that imports the OpenTelemetry packages; `telemetry.ts` loads
 * it with a dynamic import, so with telemetry off no OTEL file is fetched.
 * The packages are experimental: their versions are pinned in `package.json`.
 */
import { DocumentLoadInstrumentation } from "@opentelemetry/browser-instrumentation/experimental/document-load";
import { FetchInstrumentation } from "@opentelemetry/browser-instrumentation/experimental/fetch";
import { WebVitalsInstrumentation } from "@opentelemetry/browser-instrumentation/experimental/web-vitals";
import { startBrowserSdk } from "@opentelemetry/browser-sdk";
import { pagePattern } from "./pagePattern";

const NAVIGATION_URL = "browser.web_vital.navigation_url";

export function startTelemetry(apiUrl: string): void {
  const loadedPage = pagePattern(window.location.pathname);
  // A string here matches only the whole URL, so the prefix needs a pattern.
  const apiOrigin = new RegExp(
    `^${apiUrl.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`,
  );
  startBrowserSdk({
    serviceName: "meridian-web",
    instrumentations: [
      new DocumentLoadInstrumentation(),
      new FetchInstrumentation({
        propagateTraceHeaderCorsUrls: [apiOrigin],
        // The relay, and the prefetches of Next, which are not calls of ours.
        ignoreUrls: [/\/telemetry\//, /[?&]_rsc=/],
        requestHook: (span) =>
          span.setAttribute(
            "meridian.page",
            pagePattern(window.location.pathname),
          ),
      }),
      new WebVitalsInstrumentation({
        reportSoftNavs: true,
        sanitizeUrl: (url) => pagePattern(new URL(url).pathname),
      }),
    ],
    traces: { exportConfig: { url: `${apiUrl}/telemetry/v1/traces` } },
    logs: {
      exportConfig: { url: `${apiUrl}/telemetry/v1/logs` },
      processors: [
        {
          onEmit: (record) =>
            record.setAttribute(
              "meridian.page",
              record.attributes[NAVIGATION_URL] ?? loadedPage,
            ),
          forceFlush: async () => {},
          shutdown: async () => {},
        },
      ],
    },
  });
}
