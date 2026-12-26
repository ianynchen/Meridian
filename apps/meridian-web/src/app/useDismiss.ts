import { type RefObject, useEffect } from "react";

/** While `open`: Escape calls `onEscape`; a press or a focus outside of `inside` calls `onLeave`. */
export function useDismiss(
  open: boolean,
  inside: RefObject<HTMLElement | null>,
  onEscape: () => void,
  onLeave: () => void,
) {
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onEscape();
    };
    const away = (e: Event) => {
      if (!inside.current?.contains(e.target as Node)) onLeave();
    };
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("focusin", away);
    };
  });
}
