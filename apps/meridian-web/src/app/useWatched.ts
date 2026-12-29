import { useEffect, useMemo, useState } from "react";
import type { Read } from "../lib/promptsApi";

const POLL_MS = 10_000;
/** The event of `window` after a start, a stop, a decision or a save of the settings: the header and the page "Prompts" read again. */
const CHANGED = "meridian:improvement";

export const improvementChanged = () =>
  window.dispatchEvent(new Event(CHANGED));

/** The rules of `useWatched`. `refresh` always reads, and only the latest read is shown. `tick` reads
 * when no read is in flight, the tab is in view, and either no read was good yet or `changes` says
 * that the state can change by itself. */
export function watcher<T>(
  read: () => Promise<Read<T>>,
  changes: (data: T) => boolean,
  show: (found: Read<T>) => void,
  hidden: () => boolean,
) {
  let newest = 0;
  let reading = false;
  let data: T | undefined;
  async function refresh() {
    const mine = ++newest;
    reading = true;
    const found = await read();
    if (mine !== newest) return; // a later read has the later state
    reading = false;
    data = found.data ?? data;
    show(found);
  }
  async function tick() {
    if (reading || hidden()) return; // back in view, the focus reads
    if (data === undefined || changes(data)) await refresh();
  }
  return { refresh, tick };
}

/** What `read` gives: at first, for each new `key`, when the window gets the focus, after
 * `improvementChanged`, and each 10 seconds by the rules of `watcher`. `data` is of the last read
 * that was good; `error` is of the last one. `refresh` reads now, for the
 * page's own acts. Give functions that stay the same. */
export function useWatched<T>(
  read: () => Promise<Read<T>>,
  changes: (data: T) => boolean,
  key = "",
): { data?: T; error: string; refresh: () => Promise<void> } {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const { refresh, tick } = useMemo(
    () =>
      watcher(
        read,
        changes,
        (found) => {
          setError(found.error);
          if (found.data !== undefined) setData(found.data);
        },
        () => document.hidden,
      ),
    [read, changes],
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: a new key reads again
  useEffect(() => {
    void refresh();
  }, [refresh, key]);

  useEffect(() => {
    window.addEventListener("focus", refresh);
    window.addEventListener(CHANGED, refresh);
    const timer = setInterval(tick, POLL_MS);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener(CHANGED, refresh);
      clearInterval(timer);
    };
  }, [refresh, tick]);

  return { data, error, refresh };
}
