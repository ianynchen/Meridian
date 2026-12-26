import { afterEach, expect, it, vi } from "vitest";
import type { SettingsOut } from "../../lib/settings";
import { saveSettings } from "./saveSettings";

const settings = { agents: { improve_rounds: 50 } } as SettingsOut;
const answer = (status: number, body: unknown) =>
  vi.fn<typeof fetch>(async () => Response.json(body, { status }));

/** How many times the header and the page "Prompts" are told to read again. */
function told() {
  const window = new EventTarget();
  vi.stubGlobal("window", window);
  const heard = vi.fn();
  window.addEventListener("meridian:improvement", heard);
  return heard;
}
afterEach(() => vi.unstubAllGlobals());

it("a good save tells the header, which shows two of the settings", async () => {
  const heard = told();
  const { data } = await saveSettings(settings, answer(200, settings));
  expect(data).toEqual(settings);
  expect(heard).toHaveBeenCalledTimes(1);
});
it("a refused save changes nothing, so it tells nothing", async () => {
  const heard = told();
  const { response } = await saveSettings(settings, answer(409, {}));
  expect(response.status).toBe(409);
  expect(heard).not.toHaveBeenCalled();
});
