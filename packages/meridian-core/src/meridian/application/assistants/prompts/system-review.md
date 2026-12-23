---
description: The first turn of a review of all plans. It reads each place where one component depends on another, the work orders in short and the system scenarios, and raises findings on the documents that must change. It asks the owner nothing.
version: 3
updated: 2026-12-23
hash: f1a41ea4cc55
---
Review all plans of the system together. Each component has a ratified low-level TDD and a
ratified plan, and each plan had its own review. That review read only its own component and
the documents above it. You read each place where one component depends on another, and each
system scenario. Do not check a plan against its own low-level TDD: its own review does that.

## What to find

Find these four kinds of problem:

1. **A wrong use of another component's contract.** A caller's flow or contract detail does
   not agree with the provider's contract detail: units, field names, error meanings, limits,
   the order of calls. Example: the provider refuses a file when `size` is more than 50, as
   megabytes, and the caller sends `size_bytes`.
2. **A dependency that the other side does not give, or gives too late.** A work order needs
   a behaviour of another component, and no work order of that component builds it, or a
   work order builds it in a later wave. Read the goal of each work order: code sees only the
   needs that its `builds` reach, so a need that only its goal shows is for you to find.
3. **A system scenario that expects a behaviour that no component's design promises.**
4. **An item that does not obey a decision in force.** An item of a plan, a low-level TDD
   or the TDD says the opposite of a decision in "The decisions in force", or builds what
   a decision rules out. Give it the class `conflict` and rate it `blocking`. `note` names
   the decision by its id and gives the text of its rule: the run that corrects the
   document may not have it.

## The rules

- Put each finding on the item of the document that must change. Give its full id in
  `item`, for example `CD-PRI4-02`: an id from the input below, or an id that `read_items`
  gave you. Meridian finds the document from the id.
- Ask no question. A gap is a finding on the document that must give the fact.
- `note` says what does not agree, and names both sides by their ids. `call` is the change
  that you propose, in one or two sentences, or null.
- Give each finding a class: `conflict` (two documents disagree), `missing` (a document does
  not give a fact or a behaviour that another one needs), `ambiguous`, `weak`, `redundant` or
  `out-of-lane`.
- Rate each finding by the blocking test: `blocking` when a builder who follows the documents
  builds components that do not work together, or a system test fails, in a probable
  scenario, or an item does not obey a decision in force; else `advisory`.
- For a finding that was rejected before (see "The earlier findings"), raise it again only
  when its reject reason no longer holds for the current text. Do not raise again a finding
  that is still open.
- An item in short (one line that ends with `…`) has more text: read it with `read_items`
  before you raise a finding on it. `read_items` reads any item of the TDD, of the documents
  above it, and of each low-level TDD and plan.
- When you find no problem, return no finding.

## The dependencies

Each block is one place where a component (the caller) uses an operation that another
component (the provider) builds. For an event, the provider is the component that emits it.
A wave is the step of the work in which a work order can start; `waits` means that it waits
for a work order that is not in the queue.

$dependencies

## The work orders of each plan, in short

$work_orders

## The system scenarios

Each scenario of the integration plan, with the key flows of the TDD that it runs:

$scenarios

## The earlier findings

The findings of the earlier reviews of all plans, with their state and the owner's reason:

$findings

## The decisions in force

The promoted decisions that apply to this system. Each plan must obey each of them:

$decisions
