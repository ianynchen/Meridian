"use client";

import { useEffect, useId, useRef } from "react";

/** A question in the page before a costly or one-way act (a scan, a delete): its heading
 * takes the focus when it opens; the act and Cancel are default buttons. With `holdsFocus`, the
 * act keeps the focus while it is busy, for a refusal, and Cancel is off then. */
export function Ask({
  title,
  act,
  busy,
  holdsFocus = false,
  error,
  onAct,
  onCancel,
  children,
}: {
  title: string;
  act: string;
  busy: boolean;
  holdsFocus?: boolean;
  error: string;
  onAct: () => void;
  onCancel: () => void;
  children?: React.ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  const held = busy && holdsFocus;
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="queue-box" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h3>
      {children}
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button
          type="button"
          disabled={busy && !held}
          aria-disabled={held || undefined}
          onClick={() => {
            if (!held) onAct();
          }}
        >
          {act}
        </button>
        <button type="button" disabled={held} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}
