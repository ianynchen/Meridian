"use client";

import { useEffect } from "react";
import { telemetryReady } from "@/lib/telemetry";

/** Starts the telemetry as the page loads, also when the page makes no API call. */
export function TelemetryStart() {
  useEffect(() => {
    void telemetryReady();
  }, []);
  return null;
}
