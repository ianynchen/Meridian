import type { components } from "@/lib/generated/api";
import { SystemForm } from "../../systems/SystemForm";

type Proposal = components["schemas"]["ProposalOut"];

/** Approve a proposed domain: its name and definition, filled with the proposal. */
export function ApproveForm({
  p,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  p: Proposal;
  busy: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  return (
    <SystemForm
      title={`Approve ${p.name}`}
      fields={[
        { name: "name", label: "Name", value: p.name, required: true },
        {
          name: "definition",
          label: "Definition",
          value: p.definition,
          required: true,
        },
      ]}
      submit="Approve"
      busy={busy}
      error={error}
      onSubmit={onSubmit}
      onCancel={onCancel}
    >
      <div>
        <p className="hint">
          A name is permanent. You cannot rename or merge it later.
        </p>
      </div>
    </SystemForm>
  );
}
