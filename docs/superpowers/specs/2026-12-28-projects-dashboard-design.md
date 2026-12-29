# Projects by system, their dependencies and their progress: design (MERIDIAN-277, MERIDIAN-276)

Status: approved by the owner, 2026-12-28.

## Why

Owner, 2026-12-27: "I'd also want a dashboard that tells me project progress. What's done, what's not yet started and what's in
progress and where." Then: "not just one. All projects", with a grouping of projects and "which projects depend on which".

Today a project is only a root PRD and the documents below it. Nothing says which system it is for, or which other project it needs.
The Projects page shows "Work orders: not built" for each project, although Meridian codes, reviews and merges work orders now.

## Goals

- One page answers for all projects: what is done, what is in progress and where, what is not started, and what waits for the owner.
- Projects are in groups by system. The PRD knows its system from the start.
- A project can depend on other projects. Meridian shows this, and warns when coding starts too early.

## Not in this work

- A report by person (MERIDIAN-292) or by team. A level above the system, such as a product.
- A dependency on one exact work order of another project, and dependencies that Meridian finds by itself.
- Dates, estimates, a percentage for a whole project, a history chart, Grafana panels.
- The progress of work that is only in Plane.

## Decided by the owner, 2026-12-28

1. The link between projects is the system.
2. The PRD names the system, and not the services or components. These stay in the TDD.
3. The "New project" form asks for the system: an existing one, a new one, or "Not known yet". The ratified TDD confirms or replaces it.
4. A dependency is set by hand on the project page. Meridian refuses a circle, shows the dependency, and warns when coding starts.
   It never blocks. Documents are never held back.
5. A dependency is complete when all work orders of the other project are merged or done.
6. The Projects page becomes the dashboard, and the server calculates it. "Where" is the stage, then the exact item: the document, or
   the work order with its step and its repo.

## Approaches

| | How | For | Against |
|---|---|---|---|
| **A. Improve the Projects page, calculate on the server (chosen)** | One request returns all projects with their progress | One page; the project page uses the same calculation, so the two cannot disagree | The Projects page changes |
| B. A separate Dashboard page | The same server work, a second page | The Projects page stays as it is | Two lists of the same projects |
| C. Calculate in the browser | More requests for each project | No new server code | Slower with each project; it already reads each document in full |

## Facts from the code

- The database permits one FRD for each PRD, and one TDD for each FRD. A TDD names one system. **So a project has at most one system.**
  (In the talk I said that a project can be in two systems. That was wrong. Work in two systems is two projects with a dependency.)
- `DocumentReads.ratified_design` gives the system that the last ratified TDD names. `SystemsService.system_named` finds it by its name.
- A work order is complete when its run is merged, or its ticket is done. `DevelopmentService` knows this only for the work orders that are
  in a wave. The ones that wait for something, for example a missing plan, are in the queue but not in its answer.
- The ticket states are only in memory, so a restart loses them. The regular poll reads only queues that are started and not paused.
- Persons build the integration work orders. Meridian sees them as done only through a ticket, and a system without an issues link has none.
- "New project" starts the research at once. So a project is "not started" only when its PRD has no saved text and no run works on it.

## Design

### 1. The project record

A new table `project`, one row for each root PRD: the PRD's id, the system chosen by a person (or none), and who marked it as done
or stopped it and when (or none). A second table `project_dependency` has the pairs "this project needs that project".

- A project from before this change has no row. It reads as "no system chosen, no dependency, not marked".
- When a system is deleted, the choice becomes "none".
- "New project" writes the PRD, the row and a new system, if there is one, in **one transaction**. A new system from the form is a normal
  system, as if a person made it on the Systems page. A name that exists already is refused, and nothing is written.

**The system of a project** is calculated when it is read: the system of the ratified TDD, if Systems has that name; else the chosen one;
else "Not known yet". Nothing is copied, so the two values cannot become different. While the TDD decides, the project page shows the system
without a way to change it, and says that the TDD names it.

### 2. The PRD and the TDD get the system

The page of the PRD shows the system next to the title. The prompts of the research, the PRD draft and the TDD draft get one more
part: the name of the system. The PRD prompt also says that the PRD does not name services or components. For the TDD draft the
system is the owner's choice; the draft can name another one only with a reason in its Design Decisions. With "Not known yet" the prompts
stay as they are now. The document type of the PRD does not change, so old PRDs stay valid.

### 3. Dependencies

On the project page: "Depends on", with a list, "Add" and "Remove". The server refuses a project that needs itself and a circle, also
through other projects, and it names the circle: "Refund page → Payment API → Refund page". The check and the write are in one
transaction, so two presses at the same time cannot make a circle.

**The warning.** The "Start wave" question on the Plans page gets one line for each needed project that is not complete, for example
"Payment API is not complete: 4 of 7 work orders are done." The owner can start all the same. "Again" for one work order does not warn,
because the wave has started already.

### 4. The progress

A new package `projects` in the application layer, above `development`. It reads, and it changes only its own two tables. One pure
function gets the facts of a project and returns its progress; a service collects the facts. `development` gets one small new read: all
work orders of a TDD's queue with their state tags, the same tags as on the Plans page. The ones that wait and are in no wave count too, so
"4 of 7" is the real number. `development` does not know about projects.

| State | When |
|---|---|
| **Done** | A person marked it as done; or each document is ratified (the PRD, the FRD, the TDD, each low-level TDD, each component's plan and the integration plan), the queue is up to date, and each work order is complete |
| **Not started** | The PRD has no saved text, and no run works on the project |
| **Stopped** | A person stopped it |
| **In progress** | Each other case |

**"Mark as done" and "Stop the project"** on the project page are new, and they are my proposal. Without the first, a project with
integration work orders and no tickets can never become done, and the projects that depend on it always get a warning. The second is for a
project that you do not want to finish. They are different, because a needed project that is stopped is a problem: the warning then
says "Payment API was stopped at 4 of 7 work orders". Plane has the same two states, "Completed" and "Closed". For both:

- Meridian refuses them while an agent works on the project.
- They pause the project's development, so no new wave starts.
- "Open again" takes the mark away. Development stays paused until the owner presses "Resume" on the Plans page.
- The project never "waits for you". The page shows who pressed it and when.

**Where** a project in progress is:

- a PRD, FRD or TDD that is a draft again keeps the project in progress: with all work orders complete, that document comes first;
- before the queue exists: the first stage that is not complete, with its document and state, for example "TDD: draft";
- with a queue: "Work orders: 4 of 7 done", then each work order that is active or waits for the owner, with its step and its repo,
  for example "WO-PAY-05 in review, repo order-api". Three at most, then "and 2 more" with a link to the Plans page.

What the owner can do is in two parts, with a separate count, so that a question is not lost between idle projects:

- **"Waits for you"**: open items in a document, as today, and a work order with the tag for the owner, for example "ready to merge".
- **"Ready to start"**: no agent works, nothing waits for you, and only the owner can start the next step. The page names it with a link:
  "Ratify the PRD", "Start the FRD", "Start the low-level TDD of COMP-3", "Start wave 2", "Build WO-INT-01 by hand".

A dependency is complete when the other project is **Done** in the table above. When work orders are not the reason, the warning gives the
true reason, for example "Payment API is not complete: the plan of COMP-4 is not ratified."

One part that cannot be read must not hide the others. That project then shows "progress not read", and the page shows the rest.

### 5. The pages

    Projects     5 projects: 1 done · 3 in progress · 1 not started      [New project]
                 1 waits for you · 1 is ready to start

    ORDER TRACKER
      Late-order alerts   IN PROGRESS   Work orders: 4 of 7 done
                          WO-PAY-05 in review, repo order-api      agent working
      Refund page         IN PROGRESS   TDD: draft                 2 items wait for you
                          depends on Payment API (4 of 7 done)
      CSV export          DONE          7 of 7 done
    NOT KNOWN YET
      Customer survey     NOT STARTED

- Groups are in the order of the system's name; "Not known yet" is last. In a group: projects that wait for the owner, then
  ready to start, in progress, not started, done, stopped.
- "1 waits for you" and "1 is ready to start" are filters: a press shows only these projects, from all systems.
- Each project in progress keeps the strip of its seven stages. One that is done, stopped or not started has no strip here (mock-up approved
  by the owner, 2026-12-28); its own page shows all stages. The stage "Work orders" now shows its real state here and on the project page.
- Each name, document and work order is a link to its page. A system's name is a link to its page in Systems,
  and that page lists the projects of the system.
- The page reads again every 10 seconds while the tab is visible.
- "Stop the project" and "Mark as done" ask first, in the page.
- The landing page shows the number of projects and what waits for the owner, from the same answer.
- The project page gets the parts "System", "Depends on", "Needed by", "Mark as done" and "Stop the project".

### 6. Speed

One request for the page, and none for each document. The number of database queries must not grow with the number of projects for the parts
that all projects have (documents, open items, runs).

The page never waits for an issue tracker. Meridian stores that a ticket is done, so a restart does not lose it. When the page is opened, it
shows the stored states, and Meridian reads the other tickets again in the background, each at most one time in 60 seconds. The next read
of the page shows the result. A ticket that cannot be read keeps its last state.

## Tests

- The pure function: a table of cases for each state and each "where", with a project that has no TDD, no queue, a queue that is out of
  date, work orders in no wave, only integration work orders left, and each next step.
- A ticket that is done stays done after a restart. A tracker that does not answer does not delay the page.
- "Mark as done" and "Stop the project" are refused while an agent works; after them, no wave starts.
- A real Postgres: the three writes of "New project" are all there or none; a circle of three projects is refused, also with two presses at
  the same time; a deleted system; a project from before the change.
- The number of queries for 5 and for 50 projects is the same for the common parts.
- The prompts with a system, and unchanged without one.
- The two pages in the browser, in the one portal theme, wide and narrow, with an empty list and one project that cannot be read.

## Calls that I made, approved by the owner

1. One system for each project, because a TDD names one system.
2. "Mark as done", "Stop the project" and "Open again", with the pause of development.
3. "Ready to start": the next step that only the owner can start, separate from "Waits for you".
4. While a ratified TDD names the system, the project page does not let you change it.
5. Meridian stores that a ticket is done.

## Left to the builder

The names of the paths and columns, how the common reads are grouped, the words of the errors, and the look of the page in the
existing style (with a screenshot check).
