/** The most characters that the API takes. */
const LONGEST = 2000;

/** The form "Refuse the new text": its reason. It holds no state; Refuse is off while the reason is
 * blank, and keeps the focus while it sends. */
export function RefuseForm({
  reason,
  busy,
  error,
  onReason,
  onRefuse,
  onCancel,
}: {
  reason: string;
  busy: boolean;
  error: string;
  onReason: (text: string) => void;
  onRefuse: () => void;
  onCancel: () => void;
}) {
  const blank = reason.trim() === "";
  return (
    <form
      className="settings sys-form"
      aria-labelledby="refuse-h"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && !blank) onRefuse();
      }}
    >
      <h3 id="refuse-h">Refuse the new text</h3>
      <div className="rows">
        <div>
          <label className="row-label" htmlFor="refuse-reason">
            Reason
          </label>
          <textarea
            id="refuse-reason"
            className="prose"
            // biome-ignore lint/a11y/noAutofocus: the owner pressed "Refuse" to write here
            autoFocus
            required
            readOnly={busy}
            rows={3}
            maxLength={LONGEST}
            aria-describedby="refuse-help"
            value={reason}
            onChange={(e) => onReason(e.target.value)}
          />
          <p id="refuse-help" className="hint">
            The next improvement gets it, so it can write a better text.
          </p>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button
          type="submit"
          disabled={blank}
          aria-disabled={busy || undefined}
        >
          Refuse
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
