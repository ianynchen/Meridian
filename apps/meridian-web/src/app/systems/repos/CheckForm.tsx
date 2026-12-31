"use client";

import type { components } from "@/lib/generated/api";
import { checkLine, proposedCheck, startLine } from "@/lib/systems";
import { SystemForm } from "../SystemForm";

type Repo = components["schemas"]["RepoOut"];

/** The check command and the start command of a repo, for the owner to edit and confirm: each with
 * what the last scan proposes under it, the CI fact, then the reasons of the proposal and what it
 * is not sure about. */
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
  const start = startLine(repo);
  const { hasCi, why, unsure, ...proposed } = proposedCheck(repo);
  const both = proposed.command && proposed.start;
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
          after: other && (
            <Proposed
              line={other}
              fills="fill the command and the CI check box"
              onUse={(form) => {
                // the command and the CI fact come from one proposal
                fill(form, "command", other);
                const ci = form.elements.namedItem("has_ci");
                (ci as HTMLInputElement).checked = hasCi;
              }}
            />
          ),
        },
        {
          name: "has_ci",
          label: "This repo has CI on pull requests",
          value: (repo.has_ci ?? hasCi) ? "on" : "",
          check: true,
        },
        {
          name: "start_command",
          label: "Start command (optional)",
          value: start.command ?? "",
          code: true,
          hint: "One line that starts the app, waits until it answers, and ends. Meridian runs it on main after each wave.",
          after: start.other && (
            <Proposed
              line={start.other}
              fills="fill the start command"
              onUse={(form) =>
                fill(form, "start_command", start.other as string)
              }
            />
          ),
        },
      ]}
      submit="Confirm"
      busy={busy}
      error={error}
      onSubmit={(v) =>
        onConfirm({
          command: v.command,
          has_ci: v.has_ci === "on",
          // always sent: the API clears a start command that is not
          start_command: v.start_command || null,
        })
      }
      onCancel={onCancel}
    >
      <Lines
        label={both ? "Why these commands" : "Why this command"}
        lines={why}
      />
      <Lines label="Check these points" lines={unsure} />
    </SystemForm>
  );
}

function fill(form: HTMLFormElement, name: string, value: string) {
  const field = form.elements.namedItem(name) as HTMLTextAreaElement;
  field.value = value;
  field.focus();
}

/** The line that the last scan proposes for the field above it. "Use it" confirms nothing. */
function Proposed({
  line,
  fills,
  onUse,
}: {
  line: string;
  fills: string;
  onUse: (form: HTMLFormElement) => void;
}) {
  return (
    <div>
      <span className="row-label">The last scan proposes:</span>
      <div className="proposed">
        <code>{line}</code>
        <button
          type="button"
          className="small"
          onClick={(e) => onUse(e.currentTarget.form as HTMLFormElement)}
        >
          Use it
          <span className="sr-only">: {fills}</span>
        </button>
      </div>
    </div>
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
