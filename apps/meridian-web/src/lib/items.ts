/** The reply that the owner sends from the choice buttons of an item: the picked choices in
 * the order of the item, then the text of "Other" when it is on. One line for each. */
export function choiceReply(
  choices: string[],
  picked: string[],
  other: string | null,
): string {
  const lines = choices.filter((c) => picked.includes(c));
  if (other?.trim()) lines.push(other.trim());
  return lines.join("\n");
}

// One line of a plan's list "The agent's calls", as the server writes it (`CALL_MARK`).
const CALL_LINE = /^(\d+)\. (\S+): (.+?) → Call: (.+)$/gm;

/** The calls of a plan's list "The agent's calls", from its text: the number of each call
 * (the server keeps the calls by number) and what its check box shows. [] for a list that
 * code did not write, for example the list of a design round. */
export function callChoices(text: string): { n: number; label: string }[] {
  return [...text.matchAll(CALL_LINE)].map((m) => ({
    n: Number(m[1]),
    label: `${m[2]}: ${m[3]} Call: ${m[4]}`,
  }));
}

/** The state of the choices of one reply box: the selected choices, whether "Other:" is
 * selected, and the text of its box. The text box is enabled only while `other` is true. */
export type ChoiceState = { picked: string[]; other: boolean; text: string };
export const CHOICE_START: ChoiceState = { picked: [], other: false, text: "" };

export type ChoiceAction =
  | { type: "pick"; choice: string; multiple: boolean }
  | { type: "other"; on: boolean; multiple: boolean }
  | { type: "all"; choices: string[] }
  | { type: "clear" }
  // `free`: the item shows no choices (yet), so the text is the owner's own answer
  | { type: "text"; text: string; free: boolean }
  // the reply of "Other:" is saved, and the selection stays (a list of calls)
  | { type: "replied" }
  | { type: "sent" };

/** One step of the choices. A radio choice and "Other:" exclude each other; a check box
 * does not change the others. Text that is typed stays when "Other:" goes off: it is only
 * not sent then. */
export function choiceReducer(
  state: ChoiceState,
  action: ChoiceAction,
): ChoiceState {
  switch (action.type) {
    case "pick":
      if (!action.multiple)
        return { ...state, picked: [action.choice], other: false };
      return {
        ...state,
        picked: state.picked.includes(action.choice)
          ? state.picked.filter((c) => c !== action.choice)
          : [...state.picked, action.choice],
      };
    case "other":
      return {
        ...state,
        other: action.on,
        picked: action.multiple || !action.on ? state.picked : [],
      };
    case "all":
      return { ...state, picked: action.choices };
    case "clear":
      return { ...state, picked: [], other: false };
    case "text":
      return {
        ...state,
        text: action.text,
        other: state.other || action.free,
      };
    case "replied":
      return { ...state, other: false, text: "" };
    case "sent":
      return CHOICE_START;
  }
}

/** Whether Accept shows on an open item. A comment is closed another way; a question is
 * accepted once the owner has replied (the server says whether the owner replied) or when it is
 * reopened or the list "The agent's calls". The server checks the same rule. */
export function canAccept(item: {
  kind: string;
  reopened: boolean;
  item_class?: string | null;
  owner_replied: boolean;
}): boolean {
  if (item.kind === "comment") return false;
  return (
    item.kind !== "question" ||
    item.reopened ||
    item.item_class === "agent-calls" ||
    item.owner_replied
  );
}
