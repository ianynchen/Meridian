import { proofLineAt, type WorkOrder } from "@/lib/workOrder";

/** A finding, or a problem outside the task. */
type Proven = Pick<WorkOrder["findings"][number], "proof" | "proof_refused">;

export const ProvenTag = ({ f }: { f: Proven }) =>
  f.proof && <span className="tag none">Proven by a run</span>;

type ExactProps = { label: string; children: React.ReactNode };

/** Text as it is stored. A long line scrolls in the box, so the box takes the keyboard focus. */
export const Box = ({ label, children }: ExactProps) => (
  // biome-ignore lint/a11y/useSemanticElements: a fieldset is for form fields
  // biome-ignore lint/a11y/noNoninteractiveTabindex: the keyboard scrolls it
  <pre tabIndex={0} role="group" aria-label={label}>
    {children}
  </pre>
);

const Exact = ({ label, children }: ExactProps) => (
  <>
    <dt>{label}</dt>
    <dd>
      <Box label={label}>{children}</Box>
    </dd>
  </>
);

/** What the run showed, or why the proof was refused; nothing for a finding with no proof. */
export function Proof({ f }: { f: Proven }) {
  if (f.proof_refused)
    return <p className="wo-refused">Proof refused: {f.proof_refused}</p>;
  if (!f.proof) return null;
  const { command, files, line, expected, exit, output } = f.proof;
  const lines = output.split("\n");
  const at = proofLineAt(output, line);
  return (
    <details className="wo-run">
      <summary>The run</summary>
      <dl>
        <Exact label="Command">{command}</Exact>
        {files.map((file) => (
          <Exact key={file.path} label={file.path}>
            {file.text}
          </Exact>
        ))}
        <Exact label="Output">
          {/* each line has its end, or a blank line before the mark would not show */}
          {lines.slice(0, Math.max(at, 0)).map((l) => `${l}\n`)}
          {at >= 0 && (
            <mark>
              <span>Proof line</span>
              {lines[at]}
            </mark>
          )}
          {lines.slice(at + 1).join("\n")}
        </Exact>
      </dl>
      <p>Expected: {expected}</p>
      <p>{exit === null ? "Stopped at the time limit" : `Exit code ${exit}`}</p>
    </details>
  );
}
