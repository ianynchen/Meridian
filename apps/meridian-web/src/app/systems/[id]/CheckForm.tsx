"use client";

import type { components } from "@/lib/generated/api";
import { checkLine, proposedCheck } from "@/lib/systems";
import { SystemForm } from "../SystemForm";

type Repo = components["schemas"]["RepoOut"];

/** The check command of a repo, for the owner to edit and confirm: the command and the CI
 * fact, then what the last scan proposes, with its reasons and what it is not sure about. */
export function CheckForm({
  repo,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  repo: Repo;
  busy: boolean;
  error: string;
  onConfirm: (body: components["schemas"]["CheckIn"]) => void;
  onCancel: () => void;
}) {
  const { command, other } = checkLine(repo);
  const { hasCi, why, unsure } = proposedCheck(repo);
  return (
    <SystemForm
      title={`Check command of ${repo.name}`}
      fields={[
        {
          name: "command",
          label: "Command",
          value: command ?? "",
          required: true,
          code: true,
          hint: "One line that installs the dependencies and runs all the checks.",
        },
        {
          name: "has_ci",
          label: "This repo has CI on pull requests",
          value: (repo.has_ci ?? hasCi) ? "on" : "",
          check: true,
        },
      ]}
      submit="Confirm"
      busy={busy}
      error={error}
      onSubmit={(v) =>
        onConfirm({ command: v.command, has_ci: v.has_ci === "on" })
      }
      onCancel={onCancel}
    >
      {other && (
        <div>
          <span className="row-label">The last scan proposes:</span>
          <div className="proposed">
            <code>{other}</code>
            <button
              type="button"
              className="small"
              onClick={(e) => {
                // the command and the CI fact come from one proposal
                const form = e.currentTarget.form as HTMLFormElement;
                const field = form.elements.namedItem(
                  "command",
                ) as HTMLTextAreaElement;
                const ci = form.elements.namedItem(
                  "has_ci",
                ) as HTMLInputElement;
                field.value = other;
                ci.checked = hasCi;
                field.focus();
              }}
            >
              Use it
              <span className="sr-only">
                : fill the command and the CI check box
              </span>
            </button>
          </div>
        </div>
      )}
      <Lines label="Why this command" lines={why} />
      <Lines label="Check these points" lines={unsure} />
    </SystemForm>
  );
}

/** A read-only row of plain text lines from the proposal; no row when there is none. */
function Lines({ label, lines }: { label: string; lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <div>
      <span className="row-label">{label}</span>
      <ul aria-label={label}>
        {lines.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </div>
  );
}
