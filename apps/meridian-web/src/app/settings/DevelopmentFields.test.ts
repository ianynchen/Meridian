import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { DevelopmentFields } from "./DevelopmentFields";

// The component has no hooks, so calling it gives the element tree; walk it for the check box.
const findCheckbox = (
  node: unknown,
): ReactElement<Record<string, unknown>> | undefined => {
  if (!node || typeof node !== "object") return undefined;
  const el = node as ReactElement<Record<string, unknown>>;
  if (el.props?.type === "checkbox") return el;
  for (const child of [el.props?.children].flat(Infinity))
    if (typeof child === "object") {
      const hit = findCheckbox(child);
      if (hit) return hit;
    }
  return undefined;
};

const fields = (swift_temp_folder?: boolean) =>
  renderToStaticMarkup(
    createElement(DevelopmentFields, {
      values:
        swift_temp_folder === undefined ? undefined : { swift_temp_folder },
      onChange: () => {},
    }),
  );
const box = (html: string) =>
  html.match(/<input[^>]*type="checkbox"[^>]*>/)?.[0];

it("the check box shows the value", () => {
  expect(box(fields(true))).toContain('checked=""');
  expect(box(fields(false))).not.toContain("checked");
});
// The owner decides on a permission: the risk must be read out with the check box.
it("the check box names the text that says what the permission opens", () => {
  const html = fields(true);
  const id = box(html)?.match(/aria-describedby="([^"]+)"/)?.[1];
  expect(html.split(`id="${id}"`)[1]).toContain(
    "other programs can also keep temporary files in them",
  );
});
it("un-checking the box reports the switch off", () => {
  let got: unknown;
  const tree = DevelopmentFields({
    values: { swift_temp_folder: true },
    onChange: (v) => {
      got = v;
    },
  });
  const box = findCheckbox(tree);
  if (!box) throw new Error("no checkbox in the tree");
  (box.props.onChange as (e: unknown) => void)({ target: { checked: false } });
  expect(got).toEqual({ swift_temp_folder: false });
});
it("with no development in meridian.toml there is no section", () =>
  expect(fields()).toBe(""));
