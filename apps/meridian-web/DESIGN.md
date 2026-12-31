---

name: Meridian
description: The portal of the document pipeline. It shows where each project is and what waits on the owner.
colors:
shell: "oklch(0.27 0.05 245)"
shell-ink: "oklch(0.96 0.01 245)"
shell-dim: "oklch(0.8 0.03 245)"
bg: "oklch(0.975 0.006 245)"
surface: "oklch(0.95 0.008 245)"
panel: "oklch(1 0 0)"
ink: "oklch(0.24 0.02 250)"
muted: "oklch(0.46 0.02 250)"
line: "oklch(0.89 0.01 250)"
line-strong: "oklch(0.78 0.015 250)"
accent: "oklch(0.45 0.16 258)"
accent-strong: "oklch(0.36 0.16 258)"
accent-tint: "oklch(0.93 0.04 258)"
danger: "oklch(0.45 0.17 28)"
ok: "oklch(0.46 0.12 152)"
ok-bg: "oklch(0.94 0.045 152)"
work: "oklch(0.47 0.1 75)"
work-bg: "oklch(0.94 0.055 85)"
you: "oklch(0.48 0.18 30)"
you-bg: "oklch(0.94 0.035 30)"
typography:
headline:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "1.728rem"
fontWeight: 650
lineHeight: 1.25
letterSpacing: "-0.01em"
title:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "1.44rem"
fontWeight: 650
lineHeight: 1.25
subtitle:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "1.2rem"
fontWeight: 600
lineHeight: 1.25
body:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "1rem"
fontWeight: 400
lineHeight: 1.6
fontFeature: "'tnum'"
label:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "0.875rem"
fontWeight: 600
lineHeight: 1.6
tag:
fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif"
fontSize: "0.78rem"
fontWeight: 600
lineHeight: 1.5
id:
fontFamily: "ui-monospace, 'SF Mono', Menlo, Consolas, monospace"
fontSize: "0.78rem"
fontWeight: 600
lineHeight: 1.4
rounded:
focus: "2px"
control: "6px"
panel: "8px"
pill: "999px"
spacing:
tag-gap: "0.4rem"
cell: "0.5rem"
row: "1.1rem"
panel: "1.5rem"
page-top: "2.5rem"
section: "3.5rem"
page-bottom: "6rem"
components:
shell:
backgroundColor: "{colors.shell}"
textColor: "{colors.shell-ink}"
typography: "{typography.label}"
padding: "0.8rem clamp(1rem, 4vw, 3rem)"
nav-link:
textColor: "{colors.shell-dim}"
nav-link-current:
textColor: "{colors.shell-ink}"
tag-ok:
backgroundColor: "{colors.ok-bg}"
textColor: "{colors.ok}"
typography: "{typography.tag}"
rounded: "{rounded.pill}"
padding: "0.05rem 0.5rem"
tag-work:
backgroundColor: "{colors.work-bg}"
textColor: "{colors.work}"
typography: "{typography.tag}"
rounded: "{rounded.pill}"
padding: "0.05rem 0.5rem"
tag-you:
backgroundColor: "{colors.you-bg}"
textColor: "{colors.you}"
typography: "{typography.tag}"
rounded: "{rounded.pill}"
padding: "0.05rem 0.5rem"
tag-none:
textColor: "{colors.muted}"
typography: "{typography.tag}"
rounded: "{rounded.pill}"
padding: "0.05rem 0.5rem"
tag-nb:
textColor: "{colors.muted}"
typography: "{typography.tag}"
rounded: "{rounded.pill}"
padding: "0.05rem 0.5rem"
button-waits:
backgroundColor: "{colors.you}"
textColor: "{colors.panel}"
typography: "{typography.label}"
rounded: "{rounded.control}"
padding: "0.45rem 0.9rem"
button-waits-hover:
backgroundColor: "oklch(0.4 0.17 30)"
textColor: "{colors.panel}"
button-primary:
backgroundColor: "{colors.shell}"
textColor: "{colors.shell-ink}"
typography: "{typography.label}"
rounded: "{rounded.control}"
padding: "0.45rem 0.9rem"
button-primary-hover:
backgroundColor: "{colors.ink}"
textColor: "{colors.shell-ink}"
button-default:
backgroundColor: "{colors.panel}"
textColor: "{colors.ink}"
rounded: "{rounded.control}"
padding: "0.35rem 0.8rem"
button-default-hover:
backgroundColor: "{colors.surface}"
button-default-disabled:
textColor: "{colors.muted}"
input:
backgroundColor: "{colors.panel}"
textColor: "{colors.ink}"
rounded: "{rounded.control}"
padding: "0.45rem 0.6rem"
panel:
backgroundColor: "{colors.panel}"
textColor: "{colors.ink}"
rounded: "{rounded.panel}"
padding: "1.25rem 1.5rem 0.5rem"
code-block:
backgroundColor: "{colors.surface}"
rounded: "{rounded.control}"
padding: "0.75rem 1rem"
---

# Design System: Meridian

## Overview

**Creative North Star: "The Project Map"**

A project is a map, not a folder. The documents of a project are one chain: product brief, PRD, FRD, TDD. After the TDD, the work is one line for each component. The page draws that chain as a line of dots, and each dot shows the state of its stage. The owner reads the line, sees what waits, and opens that document.

The system is quiet and dense. One technical owner uses it at a desk, for long sessions, on long documents. A dark blue bar at the top holds the five parts of the product. Under it, the ground is a pale blue-tinted grey with dark ink. White panels and thin rules divide the page. Colour is rare, and each state colour has one meaning. The faces are the system stacks of the device, on purpose. Each surface so far is for one of two visitor modes: Operate (the project pages) or Read (the document page).

The system does not show a part of the product as built when it is not. Such a part gets a hatched grey mark and the words "not built yet". It gets no invented data.

**Key Characteristics:**
- A dark blue shell bar, a pale blue ground, white panels, thin rules.
- Four state colours, one meaning each. An empty ring means not started.
- The stage line is the signature: a line of state dots, large on a project page, small in each row of the projects list.
- Prose stops at a reading width (52ch). Tables use the full column.
- Each state has words. Colour is never the only sign.
- System sans face for text, system monospace face for ids.

## Colors

The palette is a cool blue-tinted neutral range with one blue for links, one dark navy for the shell, and three state colours.

### Primary

- **Link Blue** (`accent`): each link in the page body, the focus outline, the border of a control that has focus.
- **Deep Link Blue** (`accent-strong`): a link on hover, and the summary line of a fold on hover.
- **Link Tint** (`accent-tint`): the text selection, and the tint that fades on the block that a link opened.

### Secondary

- **Chart Navy** (`shell`): the ground of the shell bar and of the primary button ("New project").
- **Shell Ink** (`shell-ink`): the brand name, the current part, a part on hover, the text of the primary button.
- **Shell Dim** (`shell-dim`): a part of the product that is not the current part.

### Tertiary

- **Ratified Green** (`ok` on `ok-bg`): done or ratified. A filled dot on the stage line; a tag; the state text under a small dot.
- **In-Work Amber** (`work` on `work-bg`): in work. Each document state that is not "ratified", and "agent working". A thick amber ring with an open centre on the stage line.
- **Waits Red** (`you` on `you-bg`): waits on the owner. A tag with the count of items; a ring round a large dot; the solid ground of the control that opens the first document that waits.
- **Error Red** (`danger`): the text of an error message (an element with the alert role). It is not a state of a project.

### Neutral

- **Pale Blue Ground** (`bg`): the page. Also the halo round each dot, which cuts the stage line.
- **Cool Surface** (`surface`): a code block; a button on hover.
- **White Panel** (`panel`): a panel on the ground; the ground of a button and of an input; the text on the waits control.
- **Blue-Black Ink** (`ink`): body text and headings; the hover ground of the primary button.
- **Slate Muted** (`muted`): secondary text: the crumb, a lead line, a label, a table head, an id, a list marker.
- **Hairline** (`line`): the rule between rows, blocks and folds; the border of a panel; the stripes of the hatch.
- **Strong Hairline** (`line-strong`): the rule under a page head and above a main section; the stage line; an empty ring; the border of a control.

### Named Rules

**The One Meaning Rule.** Green means done or ratified. Amber means in work. Red means waits on the owner. Hatched grey means not built in Meridian yet. An empty ring means not started. Do not give a state colour a second meaning.

**The Words With Colour Rule.** Each state colour comes with words: "ratified", "draft", "3 items wait on you", "not started", "not built yet". A dot on the stage line has its text under it or next to it.

**The Hatch Rule.** A part that Meridian does not have yet is hatched (135 degrees, a 1px `line` stripe each 5px), not coloured. The hatch cannot be read as a state of the project.

## Typography

**Display Font:** none. The largest text is the page title.
**Body Font:** the system sans stack (system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif)
**Label/Mono Font:** the system monospace stack (ui-monospace, "SF Mono", Menlo, Consolas, monospace)

**Character:** Plain and exact. The system faces are a decision, not a default: the product is a tool for long reading at a desk, and it loads no font. The monospace face marks data: an id is data.

### Hierarchy

The scale has five steps with a ratio of 1.2: 0.875rem, 1rem, 1.2rem, 1.44rem, 1.728rem.

- **Headline** (650, 1.728rem, 1.25, -0.01em): the one title of a page.
- **Title** (650, 1.44rem, 1.25): a main part of a page. It has a `line-strong` rule above it, and more space above (3.5rem) than below (1rem).
- **Subtitle** (600, 1.2rem, 1.25): a part of a section; the heading of a panel.
- **Body** (400, 1rem, 1.6): running text, at most 52ch wide. Numbers are tabular.
- **Label** (600, 0.875rem, `muted`): the term of a term list, a form label, a table caption. The same size at weight 400 is the secondary line: the crumb, the count next to a page title, the note under a panel heading.
- **Tag** (600, 0.78rem, 1.5): the text of a state tag.
- **Id** (600, 0.78rem, 1.4, monospace, `muted`): the id of a component or an item, after its name.

A table is one step tighter than body text (0.9375rem, 1.45), and its head is small and muted (0.8125rem, 600). The name of a row that is a link (a project, a part of the product) is 1.15rem at weight 650.

### Named Rules

**The Reading Width Rule.** A paragraph, a list item, a term and a heading stop at 52ch. A table, a stage line and a panel use the full column.

**The Meaning Before Ids Rule.** The name comes first in the sans face. The id comes after it, small, muted, in the monospace face. An id never stands in the place of a name.

**The Sentence Case Rule.** Headings, labels and tags are in sentence case. No text is in capitals and no text has wide letter spacing.

## Layout

One column, centred, at most 72rem wide. The side gutter is `clamp(1rem, 4vw, 3rem)`. The page starts 2.5rem under the shell bar and ends with 6rem of space. The shell bar uses the same width and gutter, so the brand name is in line with the page title.

A page starts with a head: the name of the page at the left, and at the right what waits on the owner or the main action of the page. A `line-strong` rule closes the head. A crumb (the way back) can be above the head, and a muted lead line can be under it.

Lists of rows (the four parts, the projects) have a `line-strong` rule at the top and a `line` rule under each row, with 1.1rem of space in a row. A row of the landing page is a grid: 12rem for the name, the text, then the count or tag. A block of a document shows its fields in two columns: 9.5rem for the name of the field, then the text at reading width.

The system does not have spacing custom properties. The spacing tokens in the front matter are the literal values that the stylesheet uses again and again.

Responsive changes:
- Below 48rem: the stage line turns. The stages go down the page and the line is at their left. A row of the landing page becomes one column. A table scrolls sideways, with columns of at least 9rem. A table in a panel does not scroll: each row goes down as a block, each value after its label. A fact of a project goes down as its name, its value, then its buttons.
- Below 40rem: the fields of a block become one column, the name above the text.
- From 48rem: the last column of a table is at least 11rem wide.

## Elevation & Depth

The system is flat. No surface has a shadow for depth. A panel is white on the pale ground with a 1px `line` border; that step in tone is the only depth.

`box-shadow` draws lines and rings, not depth: the 2px line under the current part in the shell bar, the ring of a "not started" tag, and the rings and halo of each dot on the stage line.

### Named Rules

**The Flat Ground Rule.** Depth comes from tone and a hairline: ground, then surface, then white panel. A blurred shadow is not in the system.

## Shapes

Corners are small and of four kinds: controls and code blocks (6px), panels (8px), tags (a full pill, 999px), and the focus outline (2px). A dot on the stage line is a circle. Rules and borders are 1px; the stage line itself is 2px. The focus sign is a 2px `accent` outline with a 2px offset; in the shell bar the outline is `shell-ink`.

The hatch (see The Hatch Rule) is the one texture. It fills a tag.

## Components

### Stage line (signature)

A line of state dots: one dot for each stage of a project, in order, on one 2px `line-strong` line. Each dot has a halo in the ground colour, which cuts the line on each side of it.

- **Done or ratified:** a dot filled with `ok`.
- **In work:** a 4px `work` ring with an open centre.
- **Not started:** an empty ring (2px, `line-strong`).
- **Waits on the owner (large size only):** a `you` ring round the dot, with a gap in the ground colour. It adds to the state of the dot; it does not replace it.
- **Large (the chain of a project page):** the seven stages of the list in seven equal columns (owner, 2026-12-03); 1rem dots; under each dot the stage name (600, 1rem). Up to the TDD: each document as a link on its own line with its tags in a row under it. After the TDD (low-level TDDs, plans, work orders): the count as one tag, then a link to the component table, the map or the work queue.
- **Small (a row of the projects list, only for a project in progress; owner, 2026-12-28):** seven stages in seven equal columns; 0.85rem dots; under each dot the stage name (600, 0.85rem) and the state in words, in the state colour.
- **Narrow window:** the line turns to the vertical (see Layout).

### Projects list

All projects, in a group for each system (`.group`: the system's name as a subtitle link in ink, then the rows). "System not known yet" is the last group.
- **Totals line:** the counts in words, muted, at the left; at the right the two filters ("2 wait on you", "2 are ready to start"). A filter is a default button with `aria-pressed`; pressed, it has the `shell` ground. It stays in its place when its count is 0, and a line then says that no project matches.
- **Row:** the title as a link, the state tag beside it; at the right what waits on the owner (`you`), "agent working" (`work`) or the next step as a link ("Next: start wave 1"). On a phone these go under the title. Then where the project is, in bold ink, with its work orders after it, and one muted line each for "Depends on" and "Needed by".
- **Quiet row:** a project that is done, stopped or not started has one muted line and no stage line. A project whose progress was not read says so in `danger`.
- **A read that fails:** the last answer stays, with one muted status line above it.

### Facts of a project

The rows State, System, Depends on and Needed by of a project page (`dl.standing`; approved mock-up, owner, 2026-12-28): the name (600, 0.875rem, ink), the value (0.875rem; links, then muted text), and its default buttons at the right. A `line-strong` rule at the top, a `line` rule under each row.
- **Box:** one at a time, under the rows: the question before "Mark as done" and "Stop the project", or a form with one select. While it is open, each button of the rows is off. Escape and Cancel close it, and the focus goes back to the button. A refusal shows in the box, and the box stays.
- **Marked project:** only "Open again", with who marked it and when. Nothing on the project page or the Plans page says that it waits on the owner.

### Warning line

`.warnline`: amber text on the amber tint (600, 0.875rem, 6px corner), in the "Start wave" question above its buttons, one line for each needed project that is not complete; the name of the project is a link in the same colour. It stops nothing. The work of the other project is in work, so amber keeps its one meaning.

### Tags

A small pill with words. It is not a control.
- **Style:** the tag type, a full pill, padding 0.05rem 0.5rem, no line break in it.
- **Kinds:** `ok` (green on green tint), `work` (amber on amber tint), `you` (red on red tint), `none` (muted text, a 1px `line-strong` ring, no ground), `nb` (muted text on the hatch).
- **With a link:** the link first, then its tags, with one gap (0.3rem down, 0.4rem across) also when they wrap.

### Buttons

Quiet and small. One strong control on a page at most.
- **Shape:** gently curved (6px).
- **Waits control:** a link with a solid `you` ground and white text (600, 0.875rem, padding 0.45rem 0.9rem). It says how many items wait and opens the first document that waits. The solid ground keeps it apart from a state tag. It is darker on hover.
- **Primary:** a link with the `shell` ground and `shell-ink` text, the same size as the waits control ("New project"). On hover the ground is `ink`. As a button (`button.solid`: "Add a system", "Scan") it has the same ground; when it is off it looks like a disabled default button, and the reason is a muted line next to it, which is also its accessible description.
- **Default:** white, a 1px `line-strong` border, 0.875rem, padding 0.35rem 0.8rem. On hover the border is `ink` and the ground is `surface`; when pressed the ground is `line`. When disabled it has no ground, a `line` border and muted text.
- **Block action:** a default button, one size smaller (0.8125rem). It always shows its border, so it reads as a button (owner, 2026-11-30). In a row of facts or of a table it is `button.small` (padding 0.15rem 0.55rem, 0.4rem between buttons).

### Cards / Containers

- **Panel:** white, a 1px `line` border, an 8px corner, padding 1.25rem 1.5rem 0.5rem, no shadow. It holds one table with a subtitle and a muted note above it. The last row has no rule. Uses: the line of work for each component; on a plan page, what the plan needs from other components.
- **Page head:** see Layout.
- **Block of a document:** no box. Blocks are divided by a `line` rule, with the id of the block above it in the monospace face.
- **Fold:** a `details` element with a `line` rule above it. The summary is a full-width line; it turns `accent-strong` on hover. A fold in a list item has no rules.

### Dependency map

The map of a project's components in build steps (the Plans page). It is an SVG that a pure function draws, not a diagram tool.
- **Steps:** one column for each build step, in order, with "Step 1", "Step 2" and so on above it. A component in a cycle has no step: it goes in the last column, "In a cycle".
- **Box:** a link with the name of the component. It has one state tag with words (`plan ratified` in `ok`, `plan draft` in `work`, or `no plan` / `no low-level TDD` in `none`), and a `you` tag with the count that waits on the owner. State colour is never alone.
- **Arrows:** from a component to the components that need it, so they run left to right, `line-strong`. An arrow of a cycle is `you` red, and the cycle is also said in words in a row above the map ("Cycle: A → B → A. Fix it in the TDD.").
- **Wide map:** the map scrolls sideways inside its own box; the page does not.
- **Phone (below 48rem):** no SVG. A list grouped by step, each component with its tags and the names of what it needs.
- The same needs also show on a plan page, in the panel "What this plan needs from other components": a table of component, its work orders, the operations, and the plan's state tag. That is the second use of the panel (see Panel).

### Work queue

The work orders of a TDD's ratified plans in waves (the Plans page, after "Before the work can start").
- **Table:** one table with the head Work order, Component, Needs (Ticket, when tickets exist; Development, when a run exists) and a column for the moves. Each wave has a header row in the `surface` tone (small, 0.875rem): "Wave 2" and, in muted weight 400, "2 work orders, can run at the same time". Each work order has a row: the title with its id in the monospace face, the component, its needs as a short range ("WO-PRI4-01, 02"), and the buttons "Earlier" and "Later".
- **Moves:** the buttons are block-action size. A move that code refuses has a disabled button; the reason is its title and its accessible description (hidden text), so the reason does not depend on hover.
- **Moved by you:** a tag after the title, with a 1px `accent` ring and `accent-strong` text, not a state colour: it marks an act of the owner, not a state.
- **Tier:** under the title of a component work order, a small native select in muted text (`small`, `standard`, `complex`; its accessible name is "Tier of WO-PRI4-01"), then the plan's reason, muted, 0.8125rem. After the owner's choice, the tag "set by you" (the style of "moved by you") is in place of the reason. The focus stays on the select after a change. An integration work order has no such line. Once the work order has a run that is not merged or closed, the select is off and "The run has started." is in place of the reason, and is its accessible description (the API refuses the change too).
- **Waiting:** below the table, a list with a rule between lines. Each line has the group in bold, the work order ids, and a link to the document that fixes the cause.
- **Openers:** "Rebuild the work queue" and "Make tickets" on one line, default buttons. "Make tickets" is off with its reason muted after it and as its accessible description: "No work queue yet.", "The queue is out of date: rebuild it first.", "No work order can get a ticket." (the API gives the reason). While a ticket run goes, both openers are off and "Tickets are being made." is their accessible description only (visually hidden): the status line says it (the API also refuses a rebuild then, "Tickets are being made: rebuild after the run").
- **Development openers:** after "Make tickets", "Start wave N" (N: the lowest wave that is not complete; an integration work order that is built by hand does not count), off with the API's reason muted after it and as its accessible description ("Make the tickets first: WO-ORD-01 has no ticket.", "Development is not set up in meridian.toml.", "A run of wave 2 is going."). When each wave is complete, or only work orders that are built by hand are left in the waves, only the reason shows. After the first start, "Pause development" or "Resume development": one button whose word changes, so the focus stays on it.
- **One box at a time:** while the rebuild question, the tickets question or the start question is open, every opener is off. A question opens in the place of its opener.
- **The tickets question:** the in-page confirmation. "Make 5 tickets?", one line on what happens ("Each work order in a wave gets one ticket, with "blocked by" links that follow its needs."), a list with the count at each target ("3 in GitHub acme/orders"), then "1 work order is skipped:" and a list, each the name, the id (small, muted, monospace), then the reason; a muted note "Waiting work orders get their tickets when they enter a wave."; "Make tickets" and "Cancel". When no work order needs a new ticket (all made, none failed), the question is "Update the tickets?" with the line "No new ticket: the run adds missing blocked-by links and writes the comments for moved, changed or removed work orders." and no target list. After "Make tickets" the focus goes to the status line; after a refusal it goes back to "Make tickets".
- **The start question:** the in-page confirmation in the place of "Start wave N": "Start wave 2?", the count of each tier ("3 work orders start: 2 small, 1 complex."), the line "An agent writes code in its own clone and commits. It cannot push.", then "Start wave 2" and "Cancel". Escape cancels; Cancel and Escape give the focus back to "Start wave N". After a start the focus goes to the development status line; a refusal (409) shows its text in the alert line and the focus goes back to the button.
- **Development status line:** a second `role="status"` line, in the style of the status line, after the first start: "2 of 2 running, 1 waiting for a slot. A slot is free again when a run ends." ("Development is paused." first while paused). The slots are those of all TDDs. The page reads the development view again every 3 seconds while a run codes or waits for a slot, or a start check is due, waits or runs, or the next wave can start and Meridian has not started it yet; it stops when none does. It also reads it when the start question opens, so that the warning lines are of now.
- **Start checks:** under the openers, a list with one line for each repo whose app Meridian starts on its branch, muted, 0.875rem, in the API's words with no full stop added ("shop starts on main (abc1234)", "Meridian starts shop on main", "shop: continued without the start check"). While development is paused, a check that has not begun adds "after you press Resume development". A red check waits on the owner: its line is in `ink` ("shop does not start on main (abc1234): exit 1") with the `you` tag "waits on you"; under it the fold "Output" (closed; the monospace face; long lines wrap and the box takes the column; no fold when there is no output) and the default buttons "Check again" (off while development is paused, with "To check again, resume development first." muted after it) and "Continue without the check". The second opens the in-page confirmation in the place of the two buttons: "Continue without the check of shop?" and "The next wave starts on a main that does not start." (while other repos hold the wave too: "The next wave then waits only for web. It starts on a main that does not start."; after the last wave: "No wave is left to start. The work ends on a main that does not start."). Escape, Cancel and a refusal give the focus back to its button; after a press the focus goes to the development status line. One visually hidden `role="status"` line, always there, holds the lines, so a screen reader announces them.
- **Development cell:** a column "Development" after Ticket, when a run exists. The state tag with words (`ok` "merged" and "done outside Meridian"; `work` "coding" and "coded"; `you` "stopped", "failed", "interrupted"; `none` "not started" and "waiting for a slot"; `nb` "not built yet" for an integration work order), then the line under it, muted, 0.8125rem, with no full stop added: for a coding run the tier, the profile of its session, its minutes (at the time of the read) and its commits ("complex · opus · 12 min · 2 commits"); else the API's line ("waits for the review", "waits for wave 2"). A design gap's line ("Waiting on the low-level TDD: <question>") is a link to its item on the low-level TDD page (`#item-<id>`): that page shows the item in its Items list, also when it is closed, scrolls to it once and gives it the landing mark. A stopped, failed or interrupted run has "Start again" under it (`button.small`, on its own line, its work order id in hidden text); off, its reason is muted under it and is its accessible description, said once when it is the line above. After a start again the focus goes to the development status line.
- **Status line:** the `role="status"` line under the openers, muted, 0.875rem, at most 52ch. "Making tickets… 5 of 12" while a run goes (the page reads the tickets again every 3 seconds); after the run, "4 tickets made, 1 failed: Bill an order `WO-BIL-01` (Plane refused the token). Press again to try the failed one.", the name before the id, the id in the monospace face. The line leaves out an error's final HTTP status ("(401)"); the Ticket cell keeps it.
- **Ticket cell:** a column "Ticket" after Needs, only when at least one work order has a ticket or a failure. A ticket is its number as a link in the id size and face (`#41`, `BILL-7`), with the target as its accessible name (`aria-label` "acme/orders#41", "Plane BILL-7"). A failure is the `you` tag "failed" with the reason under it, muted, 0.8125rem. A work order that moved, whose old ticket stayed open because work had started on it, has the link "old ticket still open" under its new ticket, in the same muted size. No ticket: the cell is empty.
- **Phone (below 48rem):** the table stacks; each work order is a block with the label before each value, and the header row of a wave stays.

### Integration plan

A section of the Plans page, after "Before the work can start" and before "Work queue". It has three states.
- **Blocked:** one lead line, then "It can start when every component has a ratified plan. 5 of 8 have one. Not yet:" and a list of each component with its reason. The button "Write the integration plan" is disabled; "Off until all 8 plans are ratified." is its accessible description and is also shown next to it. With no component listed, the API's start rule gives the reason (for example "Start the integration plan needs the TDD's latest revision ratified.").
- **Ready:** the lead line and the button. A press opens the in-page confirmation ("Write the integration plan now?", "Write it", "Cancel"), in the place of the button. After "Write it" a status line says the run started.
- **Exists:** a row with the link "Integration plan", a state tag and the counts ("9 system scenarios · 4 work orders · 2 items wait on you"). With no work order yet, the counts give way to what the plan waits for: "The agent is writing it" while its run works, "A suggestion waits on you" while the run's suggestion waits; the button does not show. A marked project waits for nobody, so its counts show and end with "nothing waits on you"; when the progress was not read, the counts have no part on what waits. A plan with no work order and neither of these shows the ready or blocked state again.
- **Waits for:** on an integration work order, a field after "Depends on". It is a list with the component's name first and its work order ids as links to the block on that plan (a run of ids is short, "WO-PRI4-01 to 04", and the link's accessible name gives the full id). Under the list, muted: "and what these need, as the work queue shows". A criterion that came from `proven_elsewhere` shows "· proven elsewhere by <component>" after its id.

### Systems

The Systems part (MERIDIAN-139, MERIDIAN-144; the model of modules MERIDIAN-219). A repo belongs to no system. A scan finds the modules of a repo (a service or a library); a person confirms them. A system is a list of modules that a person chooses. The part has three views: Systems, Modules and Repos.
- **View links:** a line of links under a page head; the current view has weight 600 and a 2px `ink` line. Each link has its count after it in weight 400 ("Modules 9"); no count while the counts load. A page reads the counts again after each of its writes.
- **Repo names:** each repo has a short name, unique (`orders`); the pages name a repo by it. A row button keeps the name in its hidden text ("Edit orders").
- **Repo URLs:** shown without `https://` and a trailing `.git` ("github.com/acme/orders"); an SSH URL stays as it is. A long issues link shows its host and its last meaningful part ("plane.acme.dev/…/BILL"); the link goes to the full URL.
- **Systems view (the list):** the head "Systems" with "Add a system" as the one solid control, the view links, the lead "A system is a list of modules that you choose.", then the rows of the Projects list: the system's name as the row link, its state tags after it, then one muted line with its modules: "6 modules in 3 repos: Binnacle, Meridian API, …" ("1 module in 1 repo: Billing"; "No modules yet"). A planned system (MERIDIAN-229) has the muted word "planned" after its name in every place that names a system, a small "Confirm" button (the system name in hidden text) after its tags, and a muted line in the place of the modules line: "From the TDD <title>, ratified 7 Dec. 2 planned modules: Auth, Billing." (the title links to the document). Confirm is off while a write runs.
- **One system:** the crumb "Systems", the name as the `h1` and "Add modules" as the one solid control. "Add modules" is off when every confirmed module is in the system; then "Every confirmed module is in <name>." is muted next to it and is its accessible description. Under the head, one line of facts: the issues link, then Edit and Delete as block-action buttons. Then the section "Modules": a table of Module (the name as a link to its row in the Modules view, `#module-<id>`, and the key small, muted, monospace), Kind (plain text, "not known" when there is none), Repo, Also in (the other systems, by name) and "Remove" (`button.small`, the module name in hidden text). The title of a planned system has "planned" after it. Below 48rem the table stacks as the work queue's.
- **Add modules:** the form in the page, "Add modules to <name>": a check box for each module that can be added, its repo name after it (small, muted, monospace), the hint "Only confirmed modules that are not in <name>. A module can be in more than one system.", and the act "Add 2 modules" ("Add 1 module"), off while no box is ticked.
- **Modules view (the module table):** the head "Systems" with the `you` tag "2 modules wait on you" when some do, the view links, a lead on what a module is. One table: a header row for each repo in the `surface` tone (its name, then muted its URL and its last scan with the commit), then a row for each module: Module (the name, the key small, muted, monospace, and the path muted under it), Kind (plain text, never a state tag, with "set by you" in the "moved by you" style when the person set it, and the reason muted under it), In systems, State (the API's tag with its reason muted under it), and the acts the API gives (Edit, Confirm, Not a module, Link, Give the repo, Retire; `button.small`, the module name in hidden text). A planned module has no repo yet: it is in a group "No repo yet" with the line "planned by a design", its planned repo name and "(new)" muted under its name, and under its tag "From the TDD <title>." (a link); the system column names its planned system with "planned" after it. The form of Give the repo is "Give <name> its repo": one list of the repos (the repo with the planned name first), the hint "No repo for it yet? Add it in the Repos view, then come back." and the act "Give the repo", off while there is no repo. The Confirm form of a module says "It goes into <system>." when a confirm puts it into a system. "Add a module" is a default button under the table, off with "Add a repo first." when there is no repo. Text from scanned code is text, never HTML. Below 48rem the table stacks as the work queue's.
- **The placement line:** on the page of a ratified TDD, one line about the planned entries in Systems: "Systems: Meridian adds the planned system and modules…" while it works; after a failure "Systems: Meridian could not add the planned entries (<error>). It tries again." with the small button "Try now"; when the entries are made "Systems: Meridian made 2 planned entries in Systems" with the link "Open Systems". The line is a status region. There is no line when the TDD has no planned entry. While it works, the page reads it again every 5 seconds.
- **Repos view:** the head "Systems" with "Scan" as the one solid control (the reason it is off and the Sextant version muted next to it), the view links, the lead, the status line, then the section "Repos": the repos table and "Add a repo". Scan scans each repo that needs a scan.
- **Repos table:** fixed columns: repo (its name in weight 600; under it, muted and 0.8125rem, its URL, the branch and issues link, its documents as links on one line, and a muted note for each fact: "These documents are from `abc1234`.", "Dependencies not installed: …", "AI descriptions: …"), main now, last scan (the commit, and "Sextant 0.3.0 · 6 Dec, 16:40" under it), state (a tag with its reason muted under it: "main moved" alone, since the commits are in their own columns; a Git line without its `ERROR:` or `fatal:` prefix), and Edit, Remove and Check command (on a second line). Commits are in the monospace face, 7 characters.
- **Check command:** the last line of the repo's cell, apart from the State column: the command in the monospace face (it wraps), then the API's tag, which always names its subject ("check command confirmed" in `ok`, "confirm the check command" or "set the check command" in `you`), with its reason muted under it. When the owner confirmed another command than the last scan proposes, a muted line gives that one ("The last scan proposes: `make check`"), and in the same way another start command ("The last scan proposes to start the app with: `make up`"); the confirmed commands stay. Its box is the form in the page: the command (a field as high as its text; Enter confirms), the check box "This repo has CI on pull requests", the field "Start command (optional)", then the read-only rows "Why this command" ("Why these commands" when the proposal has both) and "Check these points". Directly under each of the two commands, when the last scan proposes another one than the confirmed one: "The last scan proposes:" with "Use it" (it fills that field, and for the check command sets the check box to the proposal's value; it confirms nothing). Before the first confirmation the two fields hold the proposal. The act is "Confirm".
- **Form in the page:** the in-page panel with the Settings form rows (label at the left, a field at most 52ch at the right, a hint under the field). It opens in the place of what opened it and returns the focus to that button on Cancel. A repo's form: URL, Name ("Short and stable: the TDD names the repo by it."), Branch, Issues link; the Name's placeholder is the name proposed from the URL as it is typed (the API's rule: the last part, lower-case, without `.git`), and an empty Name takes it.
- **One box at a time:** in each view, while a box is open (a form or a question), every opener is off, the solid control too. A box closes with the focus back on its opener; when the act took the opener away (a Remove), the focus goes to the page's add button.
- **Delete and Remove** ask in the page with the in-page confirmation: "Delete <name>?" ("Its modules stay in Systems."), "Remove <module> from <system>?" (no second line), and in the Repos view "Remove <repo name>?" ("Its modules and their documents are deleted too."), with the act and Cancel as default buttons.
- **The scan confirmation:** each repo to scan with its reason (commits in the monospace face), then a muted line with each repo that stays and its state ("github.com/acme/orders is current. git@github.com:acme/web.git cannot read main (Repository not found.); it is not scanned."). After "Scan now" the focus goes to the status line.
- **While a scan runs:** a muted status line under the lead ("Scanning 2 repos, one after the other. You can leave this page; the scan goes on."); the page reads the repos again every 3 seconds while a repo is queued or scanning.
- **Narrow window (below 60rem):** the repos table stacks as the work queue's; each value after its label.
- **A document:** the crumb (Systems / Repos / repo), the module name as the one `h1`, "Export as Markdown" as the one solid control, then a muted scan line ("From `abc1234` (main), Sextant 0.2.0, scanned 7 Dec, 16:40."). The contents list (its `##` and `###` headings) is one wrapping line of house links under a muted "Contents"; a jump marks its heading with `.landed`. The Markdown is one column; the document's own first `# <name>` line is left out (the head carries the name), and a later `#` heading is an `h2`. Raw HTML shows as text.
- **Diagrams:** each `mermaid` block draws when it comes into view, in Mermaid's `base` theme with the house colours (white boxes, `line-strong` borders, `ink` text), in a white box with a 1px `line` border and a 6px corner. It fits the column; below 48rem it keeps a minimum width of 36rem and its box scrolls sideways, not the page. A block that Mermaid cannot draw stays as code.

### In-page confirmation

A question before a costly or one-way act (the build of the work queue, a scan, the delete of a system) is a white panel in the page, not a modal: a 1px `line-strong` border, an 8px corner, at most 46rem wide, in the place of the button. Its heading takes the focus when it opens, so a screen reader reads it. It lists the consequences, then a default button for the act ("Build anyway") and "Cancel". Cancel closes it and returns the focus to the button that opened it. The out-of-date notice of the queue uses the same panel.

### Inputs / Fields

- **Style:** white, a 1px `line-strong` border, a 6px corner, padding 0.45rem 0.6rem, at most 52ch wide. The label is above the control, muted, 0.875rem, weight 600.
- **Focus:** the border turns `accent` and the outline sits on the border.
- **Choice:** a check box or a radio button is in one line with its text, in `ink` at weight 400.

### Surprising example

An item of an FRD in "Waiting on you" and in the Items list (MERIDIAN-295), the same block in both: "Example" with the id of the requirement, the quote, then Given, When and Then in two columns (3.5rem for the term, also on a phone), and "Why look at it". Under it the question "Is this what you want?" (600) with three default buttons: "Correct"; "Change it" after its choices; "Not useful" after its reason.
- **Off:** a button that is off has its reason as its title. When the text changed, or a run works, the reason is also a line above the question, and it is the accessible description of "Correct" and "Change it".
- **Closed:** the case stays, and the state with its reason is in the place of the question. After "Correct" or "Not useful" the example stays in the Items list until a reload, and a status line under "Waiting on you" says the result ("Example REQ-LIB-007: accepted — Confirmed: added as AC-LIB-007.3").

### Tables

Full column width. Each row has a `line` rule under it; the head has a `line-strong` rule and small muted text. Cells align to the top and to the left, with no ground and no vertical rules.

### Navigation

- **Shell bar:** a `shell` bar across the window. The brand name (650, 1rem, `shell-ink`) is first, then the five parts of the product at 0.875rem with a 1.75rem gap. The parts wrap on a narrow window; there is no menu button.
- **States:** a part is `shell-dim`; on hover and when current it is `shell-ink`; the current part has a 2px line under it. A document page marks Projects as current.
- **Crumb:** a muted line (0.875rem) above the page title, with links back: "Projects / the project / the type of document".
- **Links:** `accent` with a 1px underline. On hover: `accent-strong` and a 2px underline. Links in the shell bar have no underline.

### Evolve

The group at the right end of the shell bar (MERIDIAN-259): words, then the button "Evolve". The words are an underlined link to the page "Prompts" ("4 of 10 reviews", "12 new reviews", "Round 4 of 12").
- **Ready:** the button has a `shell-ink` ground and `shell` text. **Off:** no ground, a dim border and `shell-dim` text; it keeps the focus, and the words are its accessible description. **Running:** the `work` tag "evolving" is in the place of the button. A change of the state is said once in a hidden status line.
- **A new text waits (MERIDIAN-260):** one link "Check new prompt" is in the place of the words and the button: the waits control (`you` ground), in the size of the button. It stays until the owner decides, also after a read that failed.
- **Panel:** a press opens a white panel under the button, with a 1px `line-strong` border, no shadow: the question, the facts (new reviews, rounds, time), "Start" and "Change settings". Its heading takes the focus. Escape closes it and gives the focus back; a press outside closes it. The reason of a refusal is an alert line in it.
- **Narrow window:** the group wraps to the right end of the last line of the bar.

### Prompts

The page of the improvements and the versions of the prompt. The text that waits for the owner is first ("New text", with the `you` tag "waits for you", then "Approve" as the solid control and "Refuse"); without one, the newest improvement: its state tag, the result in one sentence, the reasons as a list, the facts, and "Stop" with the in-page confirmation while it runs. Then the comparison ("4.1 → **2.0**", the new number in weight 600), the changed text, and the texts tried. Then the versions. The earlier improvements are folds; each fold line says the decision.
- **Decisions:** "Approve" and "Use this version" ask one time with the in-page confirmation. "Refuse" opens the form in the page with a reason; blank keeps its button off. The reason of a press that came too late is an alert line above the place of the pressed buttons, and the heading takes the focus. After a good press the buttons stay busy until the new data is there.
- **After an update of Meridian:** a notice under the facts says that its own text is in use again, with the default button "Keep Meridian's text". It asks nothing, because nothing in use changes. After it the notice goes and the page title takes the focus.
- **Versions:** a table with the number, the grey tag "in use", where the text comes from, and "Use this version" at the right. A version that no longer fits has the reason in the place of the button. While an improvement runs or a new text waits, there is no button, and one line above the table says why.
- **Changed text:** removed words have a line through them and muted text; new words have a line under them and the `accent-tint` ground. Hidden text says "removed" and "added". No state colour: a change is not a state.
- **Below 48rem** the tables stack as the work queue's.

### Landing mark

When a link opens a block, a section or an item of a document, that part gets the `accent-tint` ground for 2.4 seconds, and the tint fades (`cubic-bezier(0.16, 1, 0.3, 1)`). With reduced motion there is no fade: the block gets a 2px `accent` outline. This is the only motion in the system.

## Do's and Don'ts

### Do:

- **Do** use each state colour for its one meaning: `ok` done or ratified, `work` in work, `you` waits on the owner.
- **Do** put words with each state colour, in a tag or under a dot.
- **Do** show a project as a stage line. Use the large size on the page of one project and the small size in a list.
- **Do** mark a part that is not built with the hatch and the words "not built yet", and invent no data for it.
- **Do** put what waits on the owner first: at the right of the page head, and at the top of a list.
- **Do** keep prose at 52ch, and let a table, a stage line and a panel use the full column.
- **Do** put the name before the id, and set the id small, muted and in the monospace face.
- **Do** make depth with tone and a 1px rule: ground, surface, white panel.
- **Do** use the five steps of the type scale for new text, and the system stacks for the faces. A different face is an owner decision.
- **Do** keep the 2px focus outline on each control and link.

### Don't:

- **Don't** use `you` red for decoration, for emphasis or for a general warning. An error message uses `danger` text and the alert role.
- **Don't** show a state with colour only.
- **Don't** fill a part that is not built with sample data, a count or a state colour.
- **Don't** add a blurred shadow to a surface.
- **Don't** give a state tag a solid ground. The solid `you` ground belongs to the one control that opens what waits.
- **Don't** put more than one solid control in a page head.
- **Don't** set text in capitals or with wide letter spacing.
- **Don't** put a panel in a panel. A panel sits on the ground.
- **Don't** add motion for decoration. The landing mark is the only motion, and it has a reduced-motion form.
