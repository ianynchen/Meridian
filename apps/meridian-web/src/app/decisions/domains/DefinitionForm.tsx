import type { Domain } from "@/lib/domains";
import { SystemForm } from "../../systems/SystemForm";

/** Edit the definition of a registered domain. */
export function DefinitionForm({
  domain,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  domain: Domain;
  busy: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  return (
    <SystemForm
      title={`Edit the definition of ${domain.name}`}
      fields={[
        {
          name: "definition",
          label: "Definition",
          value: domain.definition,
          required: true,
        },
      ]}
      submit="Save"
      busy={busy}
      error={error}
      onSubmit={onSubmit}
      onCancel={onCancel}
    />
  );
}
