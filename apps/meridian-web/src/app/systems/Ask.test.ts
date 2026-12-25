import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Ask } from "./Ask";

/** The opening tags of the act and of Cancel. */
const buttons = (busy: boolean, holdsFocus?: boolean) =>
  renderToStaticMarkup(
    createElement(Ask, {
      title: "Remove it?",
      act: "Remove",
      busy,
      holdsFocus,
      error: "",
      onAct: () => {},
      onCancel: () => {},
    }),
  ).match(/<button[^>]*>/g);

describe("Ask", () => {
  it("while busy, turns the act off and leaves Cancel on", () => {
    expect(buttons(true)).toEqual([
      '<button type="button" disabled="">',
      '<button type="button">',
    ]);
  });

  it("with holdsFocus, keeps the act focusable while busy and turns Cancel off", () => {
    expect(buttons(true, true)).toEqual([
      '<button type="button" aria-disabled="true">',
      '<button type="button" disabled="">',
    ]);
    expect(buttons(false, true)).toEqual([
      '<button type="button">',
      '<button type="button">',
    ]);
  });
});
