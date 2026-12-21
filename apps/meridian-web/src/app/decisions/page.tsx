"use client";

import { NotBuilt } from "../NotBuilt";
import { useProposalCount, Views } from "./Views";

export default function DecisionsPage() {
  const proposals = useProposalCount();
  return (
    <>
      <Views current="waits" proposals={proposals} />
      <NotBuilt
        title="Decisions"
        will="The decisions that Binnacle holds, from every project. Today a document page shows the decisions that the document raised."
      />
    </>
  );
}
