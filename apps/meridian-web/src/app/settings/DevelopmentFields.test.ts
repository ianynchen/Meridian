import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { DevelopmentFields } from "./DevelopmentFields";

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
    "A run can then also change the temporary files of other programs of this account.",
  );
});
it("with no development in meridian.toml there is no section", () =>
  expect(fields()).toBe(""));
