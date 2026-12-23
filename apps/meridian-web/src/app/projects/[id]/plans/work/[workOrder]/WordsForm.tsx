import { useEffect, useId, useRef } from "react";

/** The owner's words for one act (a note, a close, a deferral); the box takes the focus. No Escape: it would lose
 * the words. */
export function WordsForm({
  opener,
  label,
  hint,
  submit,
  going,
  text,
  busy,
  onText,
  onSend,
  onCancel,
  children,
}: {
  opener: string;
  label: string;
  hint: string;
  submit: string;
  going: string;
  text: string;
  busy: boolean;
  onText: (t: string) => void;
  onSend: (from: HTMLElement) => void;
  onCancel: () => void;
  children: React.ReactNode;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => box.current?.focus(), []);
  return (
    <form
      className="queue-box"
      aria-label={opener}
      onSubmit={(e) => {
        e.preventDefault();
        if (button.current) onSend(button.current);
      }}
    >
      <label>
        {label}
        <textarea
          ref={box}
          required
          rows={4}
          value={text}
          readOnly={busy}
          aria-describedby={id}
          onChange={(e) => onText(e.target.value)}
        />
      </label>
      <p className="muted" id={id}>
        {hint}
      </p>
      {children}
      <div className="wo-acts">
        <button type="submit" ref={button} disabled={busy}>
          {busy ? going : submit}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
