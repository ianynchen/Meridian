import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  confirmLines,
  showTicketColumn,
  statusLine,
  ticketCell,
  ticketsOff,
} from "./tickets";

type View = components["schemas"]["TicketsOut"];
type Ticket = components["schemas"]["WaveTicketOut"];

const ticket = (t: Partial<Ticket>): Ticket => ({
  plan_id: "p",
  component: "COMP-ORD",
  work_order: "WO-ORD-01",
  title: "Order totals in the store",
  target: "GitHub acme/orders",
  state: null,
  number: null,
  ticket_name: null,
  url: null,
  error: null,
  left_open: false,
  old_url: null,
  ...t,
});

const made = (n: number, target = "GitHub acme/orders"): Ticket =>
  ticket({
    work_order: `WO-ORD-${n}`,
    target,
    state: "made",
    number: `#${n}`,
    ticket_name: `acme/orders#${n}`,
    url: `https://github.com/acme/orders/issues/${n}`,
  });

const failed = ticket({
  work_order: "WO-BIL-01",
  title: "Bill an order",
  target: "Plane BILL",
  state: "failed",
  error: "Plane refused the token",
});

const view = (v: Partial<View>): View => ({
  tickets: [],
  skipped: [],
  counts: [],
  running: false,
  off_reason: null,
  ...v,
});

describe("confirmLines", () => {
  it("asks for the count, says each target's count and lists the skipped ones", () => {
    const lines = confirmLines(
      view({
        counts: [
          { name: "GitHub acme/orders", count: 3 },
          { name: "Plane ACME/BILL", count: 2 },
        ],
        skipped: [
          {
            plan_id: "p",
            component: "COMP-CON",
            work_order: "WO-CON-03",
            title: "Read a PDF file into blocks",
            reason: "no issues link",
          },
        ],
      }),
    );
    expect(lines).toEqual({
      title: "Make 5 tickets?",
      lead: 'Each work order in a wave gets one ticket, with "blocked by" links that follow its needs.',
      targets: ["3 in GitHub acme/orders", "2 in Plane ACME/BILL"],
      skipped: [
        {
          name: "Read a PDF file into blocks",
          id: "WO-CON-03",
          reason: "no issues link",
        },
      ],
    });
  });

  it("says one ticket", () => {
    expect(
      confirmLines(view({ counts: [{ name: "GitHub acme/orders", count: 1 }] }))
        .title,
    ).toBe("Make 1 ticket?");
  });

  it("asks to update the tickets when no work order needs a new one", () => {
    expect(confirmLines(view({ tickets: [made(1)] }))).toEqual({
      title: "Update the tickets?",
      lead: "No new ticket: the run adds missing blocked-by links and writes the comments for moved, changed or removed work orders.",
      targets: [],
      skipped: [],
    });
  });
});

describe("statusLine", () => {
  it("counts the made tickets while a run goes", () => {
    const tickets = [
      ...[1, 2, 3, 4, 5].map((n) => made(n)),
      ...Array.from({ length: 7 }, (_, i) => ticket({ work_order: `W${i}` })),
    ];
    expect(statusLine(view({ tickets, running: true }))).toBe(
      "Making tickets… 5 of 12",
    );
  });

  it("names each failed work order, name before id, with its reason", () => {
    const tickets = [made(1), made(2), made(3), made(4), failed];
    expect(statusLine(view({ tickets }))).toBe(
      "4 tickets made, 1 failed: Bill an order WO-BIL-01 (Plane refused the token). Press again to try the failed one.",
    );
  });

  it("says the failed ones when more than one failed", () => {
    const other = ticket({
      ...failed,
      work_order: "WO-BIL-02",
      title: "Refund",
      error: "timed out",
    });
    expect(statusLine(view({ tickets: [made(1), failed, other] }))).toBe(
      "1 ticket made, 2 failed: Bill an order WO-BIL-01 (Plane refused the token); Refund WO-BIL-02 (timed out). Press again to try the failed ones.",
    );
  });

  it("leaves the HTTP status of the error out of the line", () => {
    const refused = ticket({
      ...failed,
      error: "Plane refused the token (401)",
    });
    expect(statusLine(view({ tickets: [made(1), refused] }))).toBe(
      "1 ticket made, 1 failed: Bill an order WO-BIL-01 (Plane refused the token). Press again to try the failed one.",
    );
  });

  it("says only the count when none failed", () => {
    expect(statusLine(view({ tickets: [made(1), made(2)] }))).toBe(
      "2 tickets made.",
    );
  });
});

describe("showTicketColumn", () => {
  it("shows the column when a work order has a ticket or a failure", () => {
    expect(showTicketColumn(view({ tickets: [ticket({}), made(1)] }))).toBe(
      true,
    );
    expect(showTicketColumn(view({ tickets: [failed] }))).toBe(true);
  });

  it("hides it when no work order has either", () => {
    expect(
      showTicketColumn(view({ tickets: [ticket({ state: "pending" })] })),
    ).toBe(false);
    expect(showTicketColumn(view({}))).toBe(false);
  });
});

describe("ticketCell", () => {
  it("links a GitHub ticket, with its repo in the accessible name", () => {
    expect(ticketCell(made(41))).toEqual({
      kind: "link",
      number: "#41",
      url: "https://github.com/acme/orders/issues/41",
      label: "acme/orders#41",
      oldUrl: null,
    });
  });

  it("names a Plane ticket by its tracker and key", () => {
    const cell = ticketCell(
      ticket({
        target: "Plane 0b6f",
        state: "made",
        number: "BILL-7",
        ticket_name: "Plane BILL-7",
        url: "u",
      }),
    );
    expect(cell).toMatchObject({ number: "BILL-7", label: "Plane BILL-7" });
  });

  it("takes the accessible name from the API, not from the target", () => {
    const cell = ticketCell({ ...made(2), ticket_name: "acme/ops!2" });
    expect(cell).toMatchObject({ label: "acme/ops!2" });
  });

  it("gives the old ticket of a moved work order when it stayed open", () => {
    expect(
      ticketCell({ ...made(9), left_open: true, old_url: "https://old/3" }),
    ).toMatchObject({ kind: "link", oldUrl: "https://old/3" });
  });

  it("gives a failure with its reason, and nothing for no ticket", () => {
    expect(ticketCell(failed)).toEqual({
      kind: "failed",
      reason: "Plane refused the token",
    });
    expect(ticketCell(ticket({}))).toBeNull();
    expect(ticketCell(ticket({ state: "pending" }))).toBeNull();
  });
});

describe("ticketsOff", () => {
  it("shows the API's reason when it gives one", () => {
    const reason = "The queue is out of date: rebuild it first";
    expect(ticketsOff(view({ off_reason: reason }), true, false)).toBe(reason);
    expect(
      ticketsOff(
        view({ running: true, off_reason: "Tickets are being made" }),
        true,
        false,
      ),
    ).toBe("Tickets are being made");
  });

  it("says why when there is no view, and nothing when the press is on", () => {
    expect(ticketsOff(null, false, false)).toBe("No work queue yet");
    expect(ticketsOff(null, true, true)).toBe("The tickets could not be read");
    expect(ticketsOff(view({}), true, false)).toBeNull();
  });
});
