import { useEffect, useRef } from "react";

/** After the render that a press or a closed panel makes, the focus goes to the first element of
 * the list that is on the page and on (a timer could run before that render). */
export function useNextFocus() {
  const next = useRef<(HTMLElement | null)[]>([]);
  useEffect(() => {
    next.current
      .find((e) => e?.isConnected && !e.matches(":disabled"))
      ?.focus();
    next.current = [];
  });
  return next;
}
