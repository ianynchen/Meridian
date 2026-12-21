"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "../../../lib/generated/client";
import { placementLine, placementPolls } from "../../../lib/systems";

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
    <p>
      <span role="status">{text}</span>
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
 * is not known yet (a read failed) or is `waiting`. */
export function PlacementLine({ documentId }: { documentId: string }) {
  const [placement, setPlacement] = useState<Placement | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // a read that began before a newer Try now reply must not replace it
  const version = useRef(0);
  const trying = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const polls = placementPolls(placement);
  useEffect(() => {
    if (!polls) return;
    let cancelled = false;
    async function read() {
      const seen = version.current;
      try {
        const { data } = await createApi().GET(
          "/documents/{document_id}/placement",
          { params: { path: { document_id: documentId } } },
        );
        if (data && !cancelled && seen === version.current) setPlacement(data);
      } catch {
        // the line is extra; the next read tries again
      }
    }
    void read();
    const timer = setInterval(() => void read(), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [polls, documentId]);

  async function tryNow() {
    if (trying.current) return;
    trying.current = true;
    setBusy(true);
    setError("");
    try {
      const { data, error: apiError } = await createApi().POST(
        "/documents/{document_id}/placement/try",
        { params: { path: { document_id: documentId } } },
      );
      if (!mounted.current) return;
      if (data) {
        version.current += 1;
        setPlacement(data);
      } else setError(errorDetail(apiError));
    } catch (e) {
      if (mounted.current) setError(String(e));
    } finally {
      trying.current = false;
      if (mounted.current) setBusy(false);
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
