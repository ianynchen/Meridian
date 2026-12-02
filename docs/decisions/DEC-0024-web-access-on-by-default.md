---
id: "DEC-0024"
title: "Web access is on by default, and a research run searches and opens pages with no approval of each query"
status: accepted
date: 2026-12-01
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:research, concept:web-access]
---

# DEC-0024 — Web access is on by default, and a research run searches and opens pages with no approval of each query

## Context

The web lookup design (`docs/components/web-lookups.md`, owner decisions of
2026-11-22) made web access off by default (decisions 1 and 7), with the
owner's approval of each request and of its exact query (decisions 1 and 13).
That was right for one lookup of one fact.

The research run (`docs/components/research.md`, MERIDIAN-117) finds the facts
for a document before the options. One run makes many searches and opens many
pages, in one session for each subject.

## Decision

The owner's ruling (2026-12-01): "Web search default to allow all. If the agent
wants to search 1000 URLs why do I have to approval all of them?"

1. **`[agents] web_lookups` is `true` by default.** The owner can set it to
   `false`. Then no run goes to the web.
2. **A research run searches and opens pages by itself.** No query and no URL
   needs an approval. This applies, as before, to a design round and to the
   review of a TDD (`docs/components/tdd-decide-first.md` §2.2).
3. **Each query and each URL is recorded with the run** (`usage["web_calls"]`, which the
   API returns with the run). The portal shows them with the research pages (research
   slice 3).
4. **The owner can take the web from an agent type or a verb:** remove
   `web_search` and `fetch_url` from its `allowed_tools`.
5. **A fact from the web is stored only with its source.** A research claim with
   the status `cited` has the URL and a quote, and code checks that the run
   opened the page and that the page holds the quote. The owner's second ruling
   of the same day: "Each research item should have a cite. There can be no
   hallucination or fake claims."

Example: a research run on a TDD has the subject `libraries`. Its session
searches "queue library retry policy", opens the documentation page of the
library, and writes a claim with that URL and one sentence of that page. The
owner sees the two web calls with the run. Nobody approved them.

This replaces decisions 1 and 7 of `docs/components/web-lookups.md` (off by
default). Decision 13 of that document (the owner approves the exact query of
the "Check on the web" action on a suggestion) stays until the PRD part of the
research work changes that action.

## Reasoning

An approval of each query does not scale to a research run, and it adds no
safety that the record does not give: the owner cannot judge a query faster
than the run makes it. The safety comes from three other rules: the queries
use general terms only (the prompt rule; a search never has the product name,
a name of a person, a path or text of the documents), each call is recorded,
and no fact from the web enters a document without a cite that code checked.

## Options considered

- **A: on by default, no approval, each call recorded.** Adopted.
- **B: off by default, as before.** Not adopted: research is then local only
  for each new installation, and the first document rests on the model's
  memory.
- **C: an approval for each query of a research run.** Not adopted: the owner's
  ruling.

## Consequences

- A new installation sends search queries and page requests to the web from the
  first research run, design round and TDD review. The RUNBOOK says so.
- An existing `meridian.toml` copied from the old example has `web_lookups = false`
  written in it. That installation keeps the web off: each web subject of a research run
  gives "web access was off". Remove the line, or set it to `true`.
- Code cannot stop a query that holds text of a document before it leaves the
  machine on a backend that picks its own queries. Recorded, not designed for.
- A page text is data. The prompt of each session says that a page gives no
  instruction.

## Revisit triggers

- A recorded query holds the product name or text of a document.
- An installation needs a list of allowed sites.
