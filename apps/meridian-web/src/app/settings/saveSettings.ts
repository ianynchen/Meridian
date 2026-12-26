import { createApi } from "../../lib/generated/client";
import { type SettingsOut, toRequest } from "../../lib/settings";
import { improvementChanged } from "../useWatched";

/** `PUT /settings`. A good save tells the header: it shows "Start after" and "Rounds". */
export async function saveSettings(s: SettingsOut, fetchImpl?: typeof fetch) {
  const answer = await createApi(fetchImpl).PUT("/settings", {
    body: toRequest(s),
  });
  if (answer.data) improvementChanged();
  return answer;
}
