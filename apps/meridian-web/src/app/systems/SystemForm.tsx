"use client";

import { Fragment, useEffect, useId, useRef, useState } from "react";

export type Field = {
  name: string;
  label: string;
  value: string;
  hint?: string;
  required?: boolean;
  /** A shell command: in the monospace face, in a box that wraps it, so all of it is read.
   * It is one line: Enter submits the form, as in the other fields. */
  code?: boolean;
  /** A check box, with its label after it: "on" when it is ticked, else empty. */
  check?: boolean;
  /** A select of these choices; `value` is the one chosen at open. */
  options?: { value: string; label: string }[];
  /** A read-only row under the field. */
  after?: React.ReactNode;
  /** The value an empty field takes, from the values typed so far; shown as its placeholder. */
  proposed?: (values: Record<string, string>) => string;
};

/** A form in the page, in the Settings form rows: a system's name and issues link, a
 * repo's URL, name, branch and issues link, its check command, or a module's fields. The fields go back as
 * text, as typed; an empty field with a proposed value goes back as that value. `children`
 * are read-only rows after the fields. `cancelOff`: Cancel is off too, while a request runs. */
export function SystemForm({
  title,
  fields,
  submit,
  busy,
  cancelOff,
  error,
  onSubmit,
  onCancel,
  children,
}: {
  title: string;
  fields: Field[];
  submit: string;
  busy: boolean;
  cancelOff?: boolean;
  error: string;
  onSubmit: (values: Record<string, string>) => void;
  onCancel: () => void;
  children?: React.ReactNode;
}) {
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  // the first control takes the focus: a field, or a check box in `children`
  useEffect(
    () =>
      form.current
        ?.querySelector<HTMLElement>("input, select, textarea")
        ?.focus(),
    [],
  );
  const [typed, setTyped] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((f) => [f.name, f.value])),
  );
  return (
    <form
      ref={form}
      className="settings sys-form"
      aria-labelledby={`${id}-h`}
      onInput={(e) => {
        const { name, value } = e.target as HTMLInputElement;
        setTyped((t) => ({ ...t, [name]: value.trim() }));
      }}
      onSubmit={(e) => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const values = Object.fromEntries(
          fields.map((f) => [f.name, String(data.get(f.name) ?? "").trim()]),
        );
        onSubmit(
          Object.fromEntries(
            fields.map((f) => [
              f.name,
              values[f.name] || f.proposed?.(values) || "",
            ]),
          ),
        );
      }}
    >
      <h3 id={`${id}-h`}>{title}</h3>
      <div className="rows">
        {fields.map((f) => {
          const control = {
            id: `${id}-${f.name}`,
            name: f.name,
            defaultValue: f.value,
            required: f.required,
            "aria-describedby": f.hint ? `${id}-${f.name}-hint` : undefined,
          };
          const row = f.check ? (
            <div>
              <label className="check">
                <input
                  type="checkbox"
                  name={f.name}
                  defaultChecked={f.value === "on"}
                />
                {f.label}
              </label>
            </div>
          ) : (
            <div>
              <label className="row-label" htmlFor={`${id}-${f.name}`}>
                {f.label}
              </label>
              {f.options ? (
                <select {...control}>
                  {f.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ) : f.code ? (
                <textarea
                  {...control}
                  rows={3}
                  spellCheck={false}
                  autoCapitalize="off"
                  onKeyDown={(e) => {
                    // an Enter that ends an IME composition is part of the typing
                    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
                    e.preventDefault();
                    if (!busy) e.currentTarget.form?.requestSubmit();
                  }}
                />
              ) : (
                <input
                  {...control}
                  className="wide"
                  placeholder={f.proposed?.(typed)}
                />
              )}
              {f.hint && (
                <p className="hint" id={`${id}-${f.name}-hint`}>
                  {f.hint}
                </p>
              )}
            </div>
          );
          return (
            <Fragment key={f.name}>
              {row}
              {f.after}
            </Fragment>
          );
        })}
        {children}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="acts">
        <button type="submit" disabled={busy}>
          {submit}
        </button>
        <button type="button" disabled={cancelOff} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
