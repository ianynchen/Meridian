"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { TYPES, typeLabel, viewOf, viewQuery } from "../../lib/reviewQuality";
import { Report } from "./Report";

/** What the reviews of one document type were worth. The type and the filter are in the URL, so
 * Back from an item gives the same view. */
function ReviewQuality() {
  const { type, filter } = viewOf(useSearchParams());
  const [busy, setBusy] = useState(false);
  const go = (nextType: string, nextFilter: string) =>
    window.history.replaceState(null, "", viewQuery(nextType, nextFilter));
  return (
    <main className="quality-page">
      <div className="head">
        <h1 id="title" tabIndex={-1}>
          Review quality
        </h1>
        <div className="act">
          <label>
            Document type
            <select
              value={type}
              disabled={busy}
              onChange={(e) => go(e.target.value, "all")}
            >
              {TYPES.map((t) => (
                <option key={t} value={t}>
                  {typeLabel(t)}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
      <p className="lead">
        An agent looks back at each review and each draft. It says which items
        were useful, which were not, and what the review missed.
      </p>
      {/* the key: another type starts with no form open and no old results */}
      <Report
        key={type}
        docType={type}
        filter={filter}
        busy={busy}
        onBusy={setBusy}
        onFilter={(next) => go(type, next)}
      />
    </main>
  );
}

export default function Page() {
  return (
    <Suspense
      fallback={
        <main>
          <p>Loading…</p>
        </main>
      }
    >
      <ReviewQuality />
    </Suspense>
  );
}
