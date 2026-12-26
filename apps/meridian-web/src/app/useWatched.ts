import { useCallback, useEffect, useRef, useState } from "react";
import type { Read } from "../lib/promptsApi";

const POLL_MS = 10_000;
/** The event of `window` after a start, a stop or a save of the settings: the header and the page "Prompts" read again. */
const CHANGED = "meridian:improvement";

export const improvementChanged = () =>
  window.dispatchEvent(new Event(CHANGED));

/** What `read` gives: at first, for each new `key`, when the window gets the focus, after
 * `improvementChanged`, and each 10 seconds while `runs` says so. `data` is of the last read that was good;
 * `error` is of the last one. Give functions that stay the same. */
export function useWatched<T>(
  read: () => Promise<Read<T>>,
  runs: (data: T) => boolean,
  key = "",
): { data?: T; error: string } {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const newest = useRef(0);

  const refresh = useCallback(async () => {
    const mine = ++newest.current;
    const found = await read();
    if (mine !== newest.current) return; // a later read has the later state
    setError(found.error);
    if (found.data !== undefined) setData(found.data);
  }, [read]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: a new key reads again
  useEffect(() => {
    void refresh();
  }, [refresh, key]);

  useEffect(() => {
    window.addEventListener("focus", refresh);
    window.addEventListener(CHANGED, refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener(CHANGED, refresh);
    };
  }, [refresh]);

  const running = data !== undefined && runs(data);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, refresh]);

  return { data, error };
}
