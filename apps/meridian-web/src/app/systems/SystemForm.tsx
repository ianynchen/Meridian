"use client";

import { useEffect, useId, useRef } from "react";

export type Field = {
  name: string;
  label: string;
  value: string;
  hint?: string;
  required?: boolean;
};

/** A form in the page, in the Settings form rows: a system's name and issues link, or a
 * repo's URL, branch and issues link. The fields go back as text, as typed. */
export function SystemForm({
  title,
  fields,
  submit,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  title: string;
  fields: Field[];
  submit: string;
  busy: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  return (
    <form
      className="settings sys-form"
      aria-labelledby={`${id}-h`}
      onSubmit={(e) => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        onSubmit(
          Object.fromEntries(
            fields.map((f) => [f.name, String(data.get(f.name) ?? "").trim()]),
          ),
        );
      }}
    >
      <h3 id={`${id}-h`}>{title}</h3>
      <div className="rows">
        {fields.map((f, i) => (
          <div key={f.name}>
            <label className="row-label" htmlFor={`${id}-${f.name}`}>
              {f.label}
            </label>
            <input
              ref={i === 0 ? first : undefined}
              className="wide"
              id={`${id}-${f.name}`}
              name={f.name}
              defaultValue={f.value}
              required={f.required}
              aria-describedby={f.hint ? `${id}-${f.name}-hint` : undefined}
            />
            {f.hint && (
              <p className="hint" id={`${id}-${f.name}-hint`}>
                {f.hint}
              </p>
            )}
          </div>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button type="submit" disabled={busy}>
          {submit}
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
