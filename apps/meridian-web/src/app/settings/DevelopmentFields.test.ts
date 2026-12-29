import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DevelopmentFields } from "./DevelopmentFields";

type Values = Parameters<typeof DevelopmentFields>[0]["values"];

// The component has no hooks, so calling it gives the element tree; walk it for the check boxes.
const checkboxes = (node: unknown): ReactElement<Record<string, unknown>>[] => {
  if (!node || typeof node !== "object") return [];
  const el = node as ReactElement<Record<string, unknown>>;
  if (el.props?.type === "checkbox") return [el];
  return [el.props?.children].flat(Infinity).flatMap(checkboxes);
};

const fields = (values: Values) =>
  renderToStaticMarkup(
    createElement(DevelopmentFields, { values, onChange: () => {} }),
  );
const boxes = (html: string) =>
  html.match(/<input[^>]*type="checkbox"[^>]*>/g) ?? [];

describe.each([
  {
    key: "swift_temp_folder",
    index: 0,
    risk: "other programs can also keep temporary files in them",
  },
  {
    key: "app_tests_outside_sandbox",
    index: 1,
    risk: "read, change and delete each file of this account, also Meridian&#x27;s keys, start programs and use the network",
  },
  {
    key: "local_services",
    index: 2,
    risk: "With Docker, an agent can read, change and delete each file of this account, also Meridian&#x27;s keys",
  },
] as const)("$key", ({ key, index, risk }) => {
  const off = {
    swift_temp_folder: false,
    app_tests_outside_sandbox: false,
    local_services: false,
  };

  it("the check box shows its own value", () => {
    const html = boxes(fields({ ...off, [key]: true }));
    expect(html.map((b) => b.includes("checked"))).toEqual([
      index === 0,
      index === 1,
      index === 2,
    ]);
  });
  // The owner decides on a permission: the risk must be read out with the check box.
  it("the check box names the text that says what the permission opens", () => {
    const html = fields(off);
    const id = boxes(html)[index]?.match(/aria-describedby="([^"]+)"/)?.[1];
    expect(html.split(`id="${id}"`)[1].split("</p>")[0]).toContain(risk);
  });
  it.each([true, false])("a click changes only this switch (to %s)", (to) => {
    let got: unknown;
    const before = {
      swift_temp_folder: !to,
      app_tests_outside_sandbox: !to,
      local_services: !to,
    };
    const tree = DevelopmentFields({
      values: before,
      onChange: (v) => {
        got = v;
      },
    });
    const change = checkboxes(tree)[index].props.onChange as (
      e: unknown,
    ) => void;
    change({ target: { checked: to } });
    expect(got).toEqual({ ...before, [key]: to });
  });
});

it("the switch says what it does", () =>
  expect(fields({ swift_temp_folder: true })).toContain(
    "Run the tests of iPhone and Mac apps outside the sandbox</label>",
  ));
it("the help says that the app tests need the Swift switch", () =>
  expect(fields({ swift_temp_folder: true })).toContain(
    "the Swift switch above",
  ));
it("an answer without the app test switch shows it off", () =>
  expect(boxes(fields({ swift_temp_folder: true }))[1]).not.toContain(
    "checked",
  ));
it("the services switch and its hint have the owner's words", () => {
  const html = fields({ swift_temp_folder: true });
  expect(html).toContain("Docker and local services in runs</label>");
  const hint = html
    .split('id="local_services-help" class="hint">')[1]
    .split("</p>")[0];
  expect(hint).toBe(
    "Runs can then use Docker and each program that listens on this machine, for example a database. With Docker, an agent can read, change and delete each file of this account, also Meridian&#x27;s keys. Use it only for repos you trust. The switch goes on only when no run works. When you switch it off, each next check and session runs without it; a coding session that is open keeps it until it ends. Only on macOS.",
  );
});
it("an answer without the services switch shows it off", () =>
  expect(boxes(fields({ swift_temp_folder: true }))[2]).not.toContain(
    "checked",
  ));
it("with no development in meridian.toml there is no section", () =>
  expect(fields(undefined)).toBe(""));
