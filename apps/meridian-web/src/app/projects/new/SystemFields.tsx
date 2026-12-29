import type { RefObject } from "react";
import { NEW_SYSTEM } from "../../../lib/projectsApi";

const REFUSAL = "new-system-refusal";

/** The system of a new project: one choice only. The name field is there only for "New system…". */
export function SystemFields({
  systems,
  notRead,
  choice,
  onChoice,
  refusal,
  nameRef,
}: {
  systems: { id: string; name: string }[];
  notRead: boolean;
  choice: string;
  onChoice: (choice: string) => void;
  refusal: string;
  nameRef?: RefObject<HTMLInputElement | null>;
}) {
  return (
    <>
      <label>
        System{" "}
        <select
          name="system"
          value={choice}
          onChange={(e) => onChoice(e.target.value)}
          aria-describedby="system-hint"
        >
          <option value="">Not known yet</option>
          {systems.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
          <option value={NEW_SYSTEM}>New system…</option>
        </select>
      </label>
      {choice === NEW_SYSTEM && (
        <label>
          Name of the new system{" "}
          <input
            ref={nameRef}
            name="new_system"
            required
            aria-invalid={refusal ? true : undefined}
            aria-describedby={refusal ? REFUSAL : undefined}
          />
        </label>
      )}
      {refusal && (
        <p id={REFUSAL} role="alert">
          {refusal}. Select a system above, or type another name.
        </p>
      )}
      <p className="sys-meta" id="system-hint">
        {notRead &&
          "The list of systems could not be read. You can choose “Not known yet” or a new system. "}
        The TDD confirms the system later.
      </p>
    </>
  );
}
