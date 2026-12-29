import { useEffect, useMemo, useRef, useState } from "react";
import { refusalText } from "@/lib/progress";

/** What a press gives before its box opens: the box, or a text that says why there is none. */
export type Found<B> = { box: B } | { note: string } | { error: string };

/** `focus`: where the focus goes now: to the button that was pressed, or into the box. */
export type Acting<B> = {
  box: B | null;
  busy: boolean;
  error: string;
  note: string;
  focus: "button" | "form" | null;
};

const idle = { box: null, busy: false, error: "", note: "", focus: null };

/** The rules of `useProjectActs`: one box at a time, one request at a time. An act that is done
 * reads the project again, then closes the box. A refusal keeps the box. */
export function actRules<B>(
  refresh: () => Promise<void>,
  show: (now: Acting<B>) => void,
) {
  let now: Acting<B> = idle;
  const set = (part: Partial<Acting<B>>) => {
    now = { ...now, ...part };
    show(now);
  };
  async function once(work: () => Promise<Partial<Acting<B>>>) {
    if (now.busy) return;
    set({ busy: true, error: "", note: "", focus: null });
    set({ ...(await work()), busy: false });
  }
  return {
    /** Open the box that `find` gives. */
    open: (find: () => Promise<Found<B>>) =>
      once(async () => {
        const found = await find();
        return "box" in found ? found : { ...found, focus: "button" };
      }),
    close() {
      if (!now.busy) set({ box: null, error: "", focus: "button" });
    },
    /** Run one act, which gives the refusal or ""; `done` is the note after it. */
    act: (call: () => Promise<string>, done = "") =>
      once(async () => {
        const refused = await call();
        if (refused)
          return {
            error: refusalText(refused),
            focus: now.box === null ? "button" : "form",
          };
        await refresh();
        return { box: null, note: done, focus: "button" };
      }),
  };
}

/** The acts of the project page, by `actRules`. The focus goes back to the button that was pressed,
 * or, when it is not there now, to the last button of its row. */
export function useProjectActs<B>(refresh: () => Promise<void>) {
  const [now, setNow] = useState<Acting<B>>(idle);
  const rules = useMemo(() => actRules<B>(refresh, setNow), [refresh]);
  const area = useRef<HTMLElement>(null);
  const pressed = useRef<{ button: HTMLElement; row: Element | null }>(null);

  useEffect(() => {
    if (now.focus === "form")
      // a question keeps its focus; the button of a form was off
      area.current?.querySelector<HTMLElement>("form select")?.focus();
    if (now.focus !== "button") return;
    const { button, row } = pressed.current ?? {};
    const to = button?.isConnected
      ? button
      : row?.querySelector<HTMLElement>("dd:last-child button:last-child");
    to?.focus();
  }, [now]);

  function press(button: HTMLElement) {
    pressed.current = { button, row: button.closest("dl > div") };
  }

  return {
    ...now,
    area,
    close: rules.close,
    open(button: HTMLElement, find: () => Promise<Found<B>>) {
      press(button);
      return rules.open(find);
    },
    /** `button` when the act has no box. */
    act(call: () => Promise<string>, button?: HTMLElement, done = "") {
      if (button) press(button);
      return rules.act(call, done);
    },
  };
}
