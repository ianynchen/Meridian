import { describe, expect, it } from "vitest";
import type { Read } from "../lib/promptsApi";
import { watcher } from "./useWatched";

/** A watcher whose reads the test ends by hand. */
function start(changes = (_: string) => true) {
  const ends: ((r: Read<string>) => void)[] = [];
  const shown: Read<string>[] = [];
  const view = { hidden: false };
  const w = watcher<string>(
    () => new Promise((end) => ends.push(end)),
    changes,
    (found) => shown.push(found),
    () => view.hidden,
  );
  const end = async (n: number, found: Read<string>) => {
    ends[n](found);
    await new Promise((r) => setTimeout(r));
  };
  return { w, ends, shown, view, end };
}

describe("watcher", () => {
  it("tries again after a first read that failed, also when nothing changes by itself", async () => {
    const { w, ends, shown, end } = start(() => false);
    void w.refresh();
    await end(0, { error: "down" });
    void w.tick();
    expect(ends).toHaveLength(2);
    await end(1, { data: "a", error: "" });
    expect(shown).toEqual([{ error: "down" }, { data: "a", error: "" }]);
    void w.tick(); // good, and it does not change by itself
    expect(ends).toHaveLength(2);
  });
  it("starts no second read while one is in flight, so a slow read shows", async () => {
    const { w, ends, shown, end } = start();
    void w.refresh();
    void w.tick();
    void w.tick();
    expect(ends).toHaveLength(1);
    await end(0, { data: "slow", error: "" });
    expect(shown).toEqual([{ data: "slow", error: "" }]);
    void w.tick();
    expect(ends).toHaveLength(2);
  });
  it("shows only the later of two reads that an event started", async () => {
    const { w, ends, shown, end } = start();
    void w.refresh();
    void w.refresh();
    await end(0, { data: "old", error: "" });
    void w.tick(); // the later one is still in flight
    expect(ends).toHaveLength(2);
    await end(1, { data: "new", error: "" });
    expect(shown).toEqual([{ data: "new", error: "" }]);
  });
  it("does not read while the tab is hidden", async () => {
    const { w, ends, view } = start();
    view.hidden = true;
    void w.tick();
    expect(ends).toHaveLength(0);
  });
});
