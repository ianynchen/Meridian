import type { components } from "./generated/api";

export type SettingsOut = components["schemas"]["SettingsOut"];
export type SettingsIn = components["schemas"]["SettingsIn"];
export type InEffect = components["schemas"]["InEffect"];

/** A limit: a whole number, "none" (no limit), or null (not set: the key is not in the file). */
export type Limit = number | "none" | null;

export const SAVED =
  "Saved. New runs use these settings; runs in progress keep the settings they started with.";
export const READ_ONLY_NOTE =
  "Change these in meridian.toml, then restart meridian serve.";

/** What the owner typed in a limit field. */
export function parseLimit(text: string): Limit | "invalid" {
  const t = text.trim();
  if (t === "") return null;
  if (t === "none") return "none";
  return /^-?\d+$/.test(t) ? Number(t) : "invalid";
}

export function limitText(value: Limit | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

export function inEffectNote(e: InEffect): string {
  return `in effect: ${e.value} (from ${e.source})`;
}

/** The save body: the settings without the read-only keys. */
export function toRequest(s: SettingsOut): SettingsIn {
  const body: Partial<SettingsOut> = { ...s };
  delete body.operator;
  delete body.portal_origin;
  delete body.in_effect;
  return body as SettingsIn;
}
