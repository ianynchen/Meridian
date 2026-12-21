"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "../../../lib/generated/client";
import { placementLine } from "../../../lib/systems";

type Placement = components["schemas"]["PlacementOut"];

const POLL_MS = 5000;

/** The line (no markup when there is no text): the API's state in words, the Try now
 * button after a failure and the link to Systems when entries wait. */
export function PlacementView({
  placement,
  busy,
  onTry,
}: {
  placement: Placement;
  busy: boolean;
  onTry: () => void;
}) {
  const text = placementLine(placement);
  if (!text) return null;
  return (
    <p role="status">
      {text}
      {placement.state === "waiting" && placement.error && (
        <>
          {" "}
          <button
            type="button"
            className="small"
            disabled={busy}
            onClick={onTry}
          >
            Try now
          </button>
        </>
      )}
      {placement.state === "done" && (
        <>
          {" "}
          <Link href="/systems">Open Systems</Link>
        </>
      )}
    </p>
  );
}

/** The state of the planned entries of a ratified TDD; read again each 5 seconds while it
 * is `waiting`. */
export function PlacementLine({ documentId }: { documentId: string }) {
  const [placement, setPlacement] = useState<Placement | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const { data } = await createApi().GET(
        "/documents/{document_id}/placement",
        { params: { path: { document_id: documentId } } },
      );
      if (data) setPlacement(data);
    } catch {
      // the line is extra; the next read tries again
    }
  }, [documentId]);
  useEffect(() => void load(), [load]);

  const waiting = placement?.state === "waiting";
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [waiting, load]);

  async function tryNow() {
    setBusy(true);
    setError("");
    try {
      const { data, error: apiError } = await createApi().POST(
        "/documents/{document_id}/placement/try",
        { params: { path: { document_id: documentId } } },
      );
      if (data) setPlacement(data);
      else setError(errorDetail(apiError));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!placement) return null;
  return (
    <>
      <PlacementView placement={placement} busy={busy} onTry={tryNow} />
      {error && <p role="alert">{error}</p>}
    </>
  );
}
