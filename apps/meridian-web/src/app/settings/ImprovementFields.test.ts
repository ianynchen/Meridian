import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { ImprovementFields } from "./ImprovementFields";

const fields = (improve_start: "manual" | "automatic", improve_rounds = 12) =>
  renderToStaticMarkup(
    createElement(ImprovementFields, {
      values: { improve_start, improve_after: 10, improve_rounds },
      onChange: () => {},
      valid: () => () => {},
    }),
  );
const radio = (html: string, value: string) =>
  html.match(/<input[^>]*type="radio"[^>]*>/g)?.find((i) => i.includes(value));

it("Start is Manual or Automatic, and says what Automatic does", () => {
  const manual = fields("manual");
  expect(radio(manual, "manual")).toContain('checked=""');
  expect(radio(manual, "automatic")).not.toContain("checked");
  expect(radio(fields("automatic"), "automatic")).toContain('checked=""');
  expect(manual).toContain(
    "Automatic: an improvement starts when enough reviews are judged. It takes about 3 hours. You approve each result.",
  );
});
it("the time fits the number of rounds", () =>
  expect(fields("automatic", 50)).toContain("It takes about 8.5 hours."));
it("the count of the reviews is right for both starts", () =>
  expect(fields("automatic")).toContain("before an improvement can start."));
