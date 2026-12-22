/** The form "Discard this decision": the field Reason. It holds no state: `reason` comes
 * in, `onReason` carries the edit out; Discard is off while the reason is blank. */
export function DiscardForm({
  reason,
  busy,
  error,
  onReason,
  onFirst,
  onDiscard,
  onCancel,
}: {
  reason: string;
  busy: boolean;
  error: string;
  onReason: (text: string) => void;
  onFirst: (el: HTMLElement | null) => void;
  onDiscard: () => void;
  onCancel: () => void;
}) {
  const blank = reason.trim() === "";
  return (
    <form
      className="settings sys-form"
      aria-labelledby="discard-h"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && !blank) onDiscard();
      }}
    >
      <h3 id="discard-h">Discard this decision</h3>
      <p className="hint">
        The decision goes out of force and goes to no agent run. This cannot be
        undone.
      </p>
      <div className="rows">
        <div>
          <label className="row-label" htmlFor="discard-reason">
            Reason
          </label>
          <textarea
            id="discard-reason"
            ref={onFirst}
            required
            readOnly={busy}
            rows={3}
            value={reason}
            onChange={(e) => onReason(e.target.value)}
          />
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button type="submit" disabled={busy || blank}>
          Discard
        </button>{" "}
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
