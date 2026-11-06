"use client";

import { useEffect, useState } from "react";
import { getHealth } from "@/lib/generated/client";

/**
 * The scaffold's one page: it asks `meridian-router` whether it is up and
 * shows the answer.
 *
 * A client component on purpose, against the framework's grain. DEC-0009 names
 * this tension explicitly: server components fetching data directly are the
 * idiomatic pattern and are precisely what rule 2 forbids, and a server-side
 * fetch would also carry the operator's credential into work the operator did
 * not request (rule 1). Fetching from the browser keeps both rules intact and
 * keeps the build free of network access.
 */
export default function HomePage() {
  const [status, setStatus] = useState("checking…");

  useEffect(() => {
    getHealth()
      .then((health) => setStatus(health.status))
      .catch((error: unknown) => setStatus(`unreachable (${String(error)})`));
  }, []);

  return (
    <main>
      <h1>Meridian</h1>
      <p data-testid="api-health">meridian-router: {status}</p>
    </main>
  );
}
