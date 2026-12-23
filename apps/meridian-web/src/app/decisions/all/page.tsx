"use client";

import { useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import type { Filter, Row } from "../../../lib/decisionFilter";
import { AllTable } from "../AllTable";
import { DecisionsHead } from "../DecisionsHead";
import {
  useProposalCount,
  useUnpinnedCount,
  useWaitingCount,
  Views,
} from "../Views";

/** The view "All" of Decisions: the promoted decisions that are in force. The API gives
 * all rows; the filters work here (shortcut: fine for hundreds, then move them to the server). */
export default function AllPage() {
  const proposals = useProposalCount();
  const waits = useWaitingCount();
  const unpinned = useUnpinnedCount();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [readError, setReadError] = useState("");
  const [filter, setFilter] = useState<Filter>({
    domain: "",
    system: "",
    module: "",
  });

  useEffect(() => {
    createApi()
      .GET("/decisions/all")
      .then(({ data, error }) => {
        if (data) setRows(data);
        else setReadError(errorDetail(error));
      })
      .catch((e: unknown) => setReadError(String(e)));
  }, []);

  return (
    <main>
      <DecisionsHead />
      <Views
        current="all"
        proposals={proposals}
        waits={waits}
        all={rows?.length ?? null}
        unpinned={unpinned}
      />
      {rows ? (
        <>
          <p className="lead">The promoted decisions that are in force.</p>
          <AllTable rows={rows} filter={filter} onFilter={setFilter} />
        </>
      ) : readError ? (
        <p role="alert">{readError}</p>
      ) : (
        <p className="lead">Reading the decisions…</p>
      )}
    </main>
  );
}
