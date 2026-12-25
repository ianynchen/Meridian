import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { CountsTable } from "./CountsTable";

const counts = {
  items: 12,
  useful: 6,
  wrong_document: 2,
  bad_question: 3,
  nothing: 1,
  not_decided: 0,
};

it("shows each count under its name, and a dash where a round has no misses", () => {
  const out = renderToStaticMarkup(
    CountsTable({
      caption: "Items by review",
      first: "Round",
      rows: [
        { id: "0", name: "Drafting", counts, missed: null },
        { id: "1", name: "Review 1", counts, useful: "6 (50%)", missed: 2 },
      ],
    }),
  );
  expect(out).toContain("<caption");
  expect(out).toContain('<td data-label="Bad question">3</td>');
  expect(out).toContain('<td data-label="Useful">6 (50%)</td>');
  expect(out).toContain('<td data-label="Missed">2</td>');
  expect(out).toContain('<span class="sr-only">not counted</span>');
});

it("has no column Missed when no row has one", () =>
  expect(
    renderToStaticMarkup(
      CountsTable({
        caption: "Items by prompt",
        first: "Prompt",
        rows: [{ id: "0", name: "review v10", sub: "sonnet", counts }],
      }),
    ),
  ).not.toContain("Missed"));
