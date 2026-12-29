import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SystemForm } from "./SystemForm";

const cancel = (over: { busy: boolean; cancelOff?: boolean }) =>
  renderToStaticMarkup(
    createElement(SystemForm, {
      title: "Add",
      fields: [],
      submit: "Add",
      error: "",
      onSubmit: () => {},
      onCancel: () => {},
      ...over,
    }),
  ).match(/<button[^>]*>/g)?.[1];

describe("SystemForm", () => {
  it("turns Cancel off only when its page says so, not with the submit button", () => {
    expect(cancel({ busy: true })).toBe('<button type="button">');
    expect(cancel({ busy: true, cancelOff: true })).toBe(
      '<button type="button" disabled="">',
    );
  });
});
