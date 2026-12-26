import { useState } from "react";
import { timeText } from "@/lib/improvement";
import { parseCount, type SettingsOut } from "@/lib/settings";

type Values = Pick<
  SettingsOut["agents"],
  "improve_start" | "improve_after" | "improve_rounds"
>;

const STARTS = [
  { value: "manual", label: "Manual" },
  { value: "automatic", label: "Automatic" },
] as const;

const FIELDS = [
  {
    key: "improve_after",
    label: "Start after",
    unit: "reviews",
    most: 1000,
    help: "How many new reviews must be judged before an improvement can start.",
  },
  {
    key: "improve_rounds",
    label: "Rounds",
    unit: "",
    most: 50,
    help: "The most new texts that one improvement tries. Each round takes about 6 minutes.",
  },
] as const;

/** One number; it keeps the typed text, so a wrong entry stays on screen (marked). */
function CountField({
  field: { key, label, unit, most, help },
  value,
  onChange,
  onValid,
}: {
  field: (typeof FIELDS)[number];
  value: number;
  onChange: (value: number) => void;
  onValid: (ok: boolean) => void;
}) {
  const [text, setText] = useState(String(value));
  return (
    <div>
      <label htmlFor={key} className="row-label">
        {label}
      </label>
      <div>
        <input
          id={key}
          className="count"
          inputMode="numeric"
          value={text}
          aria-invalid={parseCount(text, most) === "invalid"}
          aria-describedby={`${key}-help`}
          onChange={(e) => {
            const typed = parseCount(e.target.value, most);
            setText(e.target.value);
            onValid(typed !== "invalid");
            if (typed !== "invalid") onChange(typed);
          }}
        />{" "}
        <span className="unit">{unit}</span>
        <p id={`${key}-help`} className="hint">
          {help} A whole number from 1 to {most}.
        </p>
      </div>
    </div>
  );
}

/** Who starts an improvement: the owner, or Meridian. */
function StartField({
  value,
  rounds,
  onChange,
}: {
  value: Values["improve_start"];
  rounds: number;
  onChange: (value: Values["improve_start"]) => void;
}) {
  return (
    <div>
      <span className="row-label" id="improve_start">
        Start
      </span>
      <div>
        <fieldset
          className="checks"
          aria-labelledby="improve_start"
          aria-describedby="improve_start-help"
        >
          {STARTS.map((start) => (
            <label key={start.value}>
              <input
                type="radio"
                name="improve_start"
                value={start.value}
                checked={value === start.value}
                onChange={() => onChange(start.value)}
              />
              {start.label}
            </label>
          ))}
        </fieldset>
        <p id="improve_start-help" className="hint">
          Automatic: an improvement starts when enough reviews are judged. It
          takes {timeText(rounds)}. You approve each result.
        </p>
      </div>
    </div>
  );
}

/** The section "Prompt improvement". A new `key` of it shows new values. */
export function ImprovementFields({
  values,
  onChange,
  valid,
}: {
  values: Values;
  onChange: (patch: Partial<Values>) => void;
  valid: (id: string) => (ok: boolean) => void;
}) {
  return (
    <section aria-labelledby="improvement">
      <h2 id="improvement">Prompt improvement</h2>
      <div className="rows">
        <StartField
          value={values.improve_start}
          rounds={values.improve_rounds}
          onChange={(improve_start) => onChange({ improve_start })}
        />
        {FIELDS.map((field) => (
          <CountField
            key={field.key}
            field={field}
            value={values[field.key]}
            onChange={(value) => onChange({ [field.key]: value })}
            onValid={valid(field.key)}
          />
        ))}
      </div>
      <p className="hint">
        A saved value is for the next improvement, not for one that runs.
      </p>
    </section>
  );
}
