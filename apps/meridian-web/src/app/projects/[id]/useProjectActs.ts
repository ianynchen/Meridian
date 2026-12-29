import { useEffect, useRef, useState } from "react";
import { refusalText } from "@/lib/progress";

/** What a press gives before its box opens: the box, or a text that says why there is none. */
export type Found<B> = { box: B } | { note: string } | { error: string };

/** The acts of the project page: one box at a time, one request at a time. An act that is done
 * reads the project again, then closes the box. A refusal keeps the box. The focus goes back to the
 * button that was pressed, or, when it is not there now, to the last button of its row. */
export function useProjectActs<B>(refresh: () => Promise<void>) {
  const [box, setBox] = useState<B | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const area = useRef<HTMLElement>(null);
  const pressed = useRef<{ button: HTMLElement; row: Element | null }>(null);
  const going = useRef(false);
  const refocus = useRef(false);

  useEffect(() => {
    if (!refocus.current || busy) return;
    refocus.current = false;
    if (box !== null) {
      // refused: a question keeps its focus; the button of a form was off
      area.current?.querySelector<HTMLElement>("form select")?.focus();
      return;
    }
    const { button, row } = pressed.current ?? {};
    const to = button?.isConnected
      ? button
      : row?.querySelector<HTMLElement>("dd:last-child button:last-child");
    to?.focus();
  }, [box, busy]);

  async function once(work: () => Promise<void>) {
    if (going.current) return;
    going.current = true;
    setBusy(true);
    setError("");
    setNote("");
    await work();
    going.current = false;
    setBusy(false);
  }

  function press(button: HTMLElement) {
    pressed.current = { button, row: button.closest("dl > div") };
  }

  /** Open the box that `find` gives. */
  function open(button: HTMLElement, find: () => Promise<Found<B>>) {
    return once(async () => {
      press(button);
      const found = await find();
      if ("box" in found) return setBox(found.box);
      refocus.current = true;
      if ("note" in found) setNote(found.note);
      else setError(found.error);
    });
  }

  function close() {
    if (going.current) return;
    refocus.current = true;
    setBox(null);
    setError("");
  }

  /** Run one act; `button` when the act has no box, `done` a text for after it. */
  function act(call: () => Promise<string>, button?: HTMLElement, done = "") {
    return once(async () => {
      if (button) press(button);
      const refused = await call();
      refocus.current = true;
      if (refused) return setError(refusalText(refused));
      await refresh();
      setBox(null);
      setNote(done);
    });
  }

  return { area, box, busy, error, note, open, close, act };
}
