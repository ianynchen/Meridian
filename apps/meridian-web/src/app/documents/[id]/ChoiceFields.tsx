import type { ChoiceAction, ChoiceState } from "../../../lib/items";

/** The answers that an item offers, then "Other:" with its text box, which is enabled only
 * while "Other:" is selected (owner, 2026-12-01). `multiple`: check boxes, with "Select all"
 * and "Clear"; else radio buttons in the group `group`. */
export function ChoiceFields({
  legend,
  choices,
  multiple = false,
  disabled,
  group,
  state: { picked, other, text },
  choose,
}: {
  legend: string;
  choices: string[];
  multiple?: boolean;
  disabled?: boolean;
  group: string;
  state: ChoiceState;
  choose: (action: ChoiceAction) => void;
}) {
  return (
    <fieldset className="choices" disabled={disabled}>
      <legend>{legend}</legend>
      {multiple && (
        <p>
          <button
            type="button"
            onClick={() => choose({ type: "all", choices })}
          >
            Select all
          </button>{" "}
          <button type="button" onClick={() => choose({ type: "clear" })}>
            Clear
          </button>
        </p>
      )}
      {choices.map((choice) => (
        <label key={choice}>
          <input
            type={multiple ? "checkbox" : "radio"}
            name={group}
            checked={picked.includes(choice)}
            onChange={() => choose({ type: "pick", choice, multiple })}
          />{" "}
          {choice}
        </label>
      ))}
      <label>
        <input
          type={multiple ? "checkbox" : "radio"}
          name={group}
          checked={other}
          onChange={(e) =>
            // no focus jump: the arrow keys also select a radio button
            choose({ type: "other", on: e.target.checked, multiple })
          }
        />{" "}
        Other:
      </label>
      <textarea
        aria-label="Other"
        disabled={!other}
        value={text}
        onChange={(e) =>
          choose({ type: "text", text: e.target.value, free: false })
        }
        rows={3}
      />
    </fieldset>
  );
}
