"use client";

import { useState } from "react";
import type { Domain } from "@/lib/domains";
import { SystemForm } from "../../systems/SystemForm";

/** Put the decisions under a registered domain: a select of the active domains, with the
 * definition of the chosen one under it. */
export function UseExistingForm({
  domains,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  domains: Domain[];
  busy: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  const [chosen, setChosen] = useState(domains[0]?.name ?? "");
  return (
    // the select's change bubbles up here: SystemForm keeps its own values
    <div
      onChange={(e) => {
        if (e.target instanceof HTMLSelectElement) setChosen(e.target.value);
      }}
    >
      <SystemForm
        title="Use an existing domain"
        fields={[
          {
            name: "domain",
            label: "Domain",
            value: chosen,
            options: domains.map((d) => ({ value: d.name, label: d.name })),
          },
        ]}
        submit="Use this domain"
        busy={busy || domains.length === 0}
        error={error}
        onSubmit={onSubmit}
        onCancel={onCancel}
      >
        <div>
          <p className="sys-meta">
            {domains.find((d) => d.name === chosen)?.definition}
          </p>
        </div>
      </SystemForm>
    </div>
  );
}
