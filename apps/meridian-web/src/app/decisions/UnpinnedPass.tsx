import { type Pass, passLine } from "../../lib/unpinned";

/** The control of the pass: the button while decisions are left, the running line while the
 * agent reads, and the error line when the last pass failed. */
export function UnpinnedPass({
  pass,
  busy,
  onPropose,
}: {
  pass: Pass;
  busy: boolean;
  onPropose: () => void;
}) {
  const line = passLine(pass);
  return (
    <>
      {line &&
        (pass.state === "running" ? (
          <p className="sys-meta" role="status">
            {line}
          </p>
        ) : (
          <p className="acts">
            <button type="button" disabled={busy} onClick={onPropose}>
              {line}
            </button>
          </p>
        ))}
      {pass.error && <p role="alert">{pass.error}</p>}
    </>
  );
}
