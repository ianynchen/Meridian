import { describe, expect, it } from "vitest";
import { type Acting, actRules } from "./useProjectActs";

/** The rules with a request that the test ends by hand. */
function start() {
  const shown: Acting<string>[] = [];
  const log: string[] = [];
  let end: (refused: string) => void = () => {};
  const rules = actRules<string>(
    async () => {
      log.push("read");
    },
    (now) => shown.push(now),
  );
  const call = () => {
    log.push("request");
    return new Promise<string>((done) => {
      end = done;
    });
  };
  return { rules, call, log, now: () => shown.at(-1), end: (r = "") => end(r) };
}

describe("actRules", () => {
  it("sends one request for a double press, reads again, then closes the box", async () => {
    const { rules, call, log, now, end } = start();
    await rules.open(async () => ({ box: "mark" }));
    const first = rules.act(call, "Done.");
    await rules.act(call);
    expect(now()).toMatchObject({ box: "mark", busy: true });
    end();
    await first;
    expect(log).toEqual(["request", "read"]);
    expect(now()).toEqual({
      box: null,
      busy: false,
      error: "",
      note: "Done.",
      focus: "button",
    });
  });
  it("keeps the box after a refusal and gives its text, and can send again", async () => {
    const { rules, call, log, now, end } = start();
    await rules.open(async () => ({ box: "need" }));
    const first = rules.act(call);
    end("A → B → A");
    await first;
    expect(now()).toMatchObject({
      box: "need",
      busy: false,
      error: "This makes a circle: A → B → A",
      focus: "form",
    });
    const again = rules.act(call);
    expect(now()?.error).toBe("");
    end();
    await again;
    expect(log).toEqual(["request", "request", "read"]);
  });
  it("does not close while a request runs", async () => {
    const { rules, call, now, end } = start();
    await rules.open(async () => ({ box: "need" }));
    const first = rules.act(call);
    rules.close();
    expect(now()?.box).toBe("need");
    end("no");
    await first;
    rules.close();
    expect(now()).toMatchObject({ box: null, error: "", focus: "button" });
  });
  it("opens no box when there is nothing to choose, and says why", async () => {
    const { rules, now } = start();
    await rules.open(async () => ({ note: "No other project exists." }));
    expect(now()).toMatchObject({
      box: null,
      note: "No other project exists.",
      focus: "button",
    });
  });
});
