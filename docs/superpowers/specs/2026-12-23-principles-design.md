# Principles: a decision for everything, who reads a decision, and "New decision" (MERIDIAN-239)

It builds on `2026-12-22-run-decisions-design.md` (MERIDIAN-222: `RunDecisions` is the one place
where a run selects its decisions) and `2026-12-23-review-decisions-design.md` (MERIDIAN-223).

## Intent

A team has rules that no document made and that belong to no single module: "Use test-driven
development always", "Use SRP and ensure loose coupling". Today a person cannot write such a rule in
Meridian. An imported one stays in "Not pinned" for ever, because the only choice there is a system
or a module. And each run reads each rule, also a rule that is not about its work.

After this work a person writes the rule by hand, says that it applies to everything, and says who
reads it.

## Goals

1. **"Applies to everything"** is a choice next to the systems and modules.
2. **Who reads it:** design, code, or both. The default is both.
3. **"New decision":** a person writes a decision, and it is in force at once.

## The owner's decisions (2026-12-23)

1. **Plans read both kinds.** So a conflict between a plan and a rule for code is found before the
   coding starts.
2. **Both values are kept in the decision, in Binnacle** (see "Approaches"). A change of one is a new
   decision that replaces the old one, in one transaction, as for a system or a module today.

From the ticket (owner, 2026-12-22): the three goals; "Not pinned" keeps one meaning, that a person
must still choose; a new decision has no promotion step.

## Who reads what

| Run | Reads the decisions for |
|---|---|
| Research, authoring and review of a PRD, an FRD, a TDD, a low-level TDD | design |
| The same runs of a plan and of an integration plan; the review of all plans of a TDD | design and code |
| The coding run and its fix rounds; the check of the change against the decisions | code |

- A decision for both kinds is read by each row. An existing decision names no kind: it is for both.
- The kind is one more condition. A decision for design that applies to the module `api` is read by
  the design runs of `api` only.
- The review of all plans starts from the TDD, not from a plan. It must ask as plan work.
- The lists of decisions that a relation can name (the promotion form, the decisions run) stay as they
  are: limited to the scope, as today, and not filtered by kind. To replace a rule of another module
  by one for everything, a person uses "Change this decision" on that rule.
- **A plan run or the review of all plans can raise a conflict on the TDD or the low-level TDD about a
  rule for code only.** This is intended: it is the early detection of the owner's decision 1. The
  run that fixes the document does not have the rule in its list, and today a finding names the
  decision only by its id. So the prompts of plan work ask for the id and the text of the rule in the
  finding.
  The design gap of a coding run goes to the low-level TDD in the same way, so it also gives both.

Example: "Use SRP and ensure loose coupling" for design. The TDD run and the plan run read it. The
coding run does not: it gets the result of the rule through the plan.

## What is stored

Two new subject references of a decision. Binnacle takes them as they are; no change there, and no
migration in Meridian.

| Value | Reference (role `subject`) |
|---|---|
| Applies to everything | kind `everything`, identifier `everything` |
| Read by one kind of work | kind `work`, identifier `design` or `code` |
| Read by both | no `work` reference |

"Both" has one form only, so a comparison of an old and a new decision needs no special case.

Rules, each in one place (`application/subjects.py` and one value object in `application/decisions`):

- **What a person declares** is one value: everything or a set of systems and modules, and the kinds
  of work. It makes the references, reads them from a decision, and compares two. The promotion, the
  change of scope, the change of a decision and the new decision all use it.
- **Pinned** = names a system, a module, or everything.
- **Everything excludes systems and modules.** Refused: both, or none of them. Refused: no kind of
  work.
- A change of scope removes all of the declared references and writes the new ones. Each other
  reference of the decision stays.

`RunDecisions` applies the filter by kind. `DecisionSweep.promoted_for` stays as it is: it already
returns a decision with no system or module, and so one for everything.

## What a person sees

**The field "Applies to"**, in each form that puts a decision in force (Promote, the choice in "Not
pinned", "Change what it applies to", "Change this decision", "New decision"):

```
Applies to    [ ] Everything
              [x] billing  system
              [ ] api      module

Who reads it  [x] Design   research, documents and their reviews
              [x] Code     coding runs and code reviews
              Plans read both.
```

- When "Everything" is selected, the systems and modules are off and not selected. When it is cleared,
  they are available again.
- With no system registered yet, "Everything" is still available.
- With nothing selected, the submit is off with the reason "Select Everything, or at least one system
  or module." With no kind: "Select who reads it."
- The forms for an existing decision start with its values. A change of the kinds only is a change.

**The lists and the page of a decision** show "everything" where they show the systems and modules, and
add "design only" or "code only" when the decision is not for both. "Not pinned" is shown only for a
decision that names none of the three.

**"New decision"** is a button on "Waits on you" and on "All". It opens a page of its own with a form:
Decision, Context, Reasoning, Applies to, Who reads it, Domain. All are required. "Record" puts the
decision in force and opens its page.

- It starts with nothing selected in "Applies to", so the person must choose.
- It has no relation. To change a decision in force, "Change this decision" is there.
- The same text, scope, kinds and domain in force already: refused with "This decision is recorded
  already."
- The person is the actor. There is no source document, and the page shows none.

## Approaches

- **A. In the decision (chosen by the owner).** One store, one transaction; the history shows who
  changed the value and when. Cost: a change of the kinds makes a new decision record.
- **B. A Meridian table by decision id.** The decision keeps its id. Not chosen: two stores can
  disagree when the second write fails, and each replacement must copy the row.

For the kinds of work, "planning" as a third kind was considered. Not chosen: a person can forget it,
and then the conflict is found only in the coding run.

## Not in this work

- The agent does not propose "everything" or a kind of work (my call, shown to the owner). In the pass
  of "Not pinned" it answers "nothing found" for such a rule, and the person chooses. The form
  "Promote" starts with both kinds.
- No filter by kind in the list "All".
- A check of documents that are ratified already against a new decision: MERIDIAN-243.
- A new decision starts no new check of an open pull request whose check is done. It is read by the
  next runs.

## Known and not solved here (MERIDIAN-230)

- A rule can disagree with a rule that is built into a prompt of Meridian. Example: "Write the tests
  after the code" against the red proof before coding. The person sees the conflict in the run.
- A decision for design only that replaces a part of a decision for both: a coding run reads the old
  decision whole, with no mark. This follows the rule of MERIDIAN-223 that only the decisions of the
  list count.
- A supplement and its base can have different readers. A code check that reads only the base gives the
  code no exception from a supplement for design only; a coding run that reads only the supplement gets
  a text that says only what is new. The form starts with the readers of the old decision, and
  "Relations" shows the readers of both.

## Left to the builder

The names of classes, fields and routes; how `RunDecisions` learns the type of the document; the split
of the form into components.

## Checks

- Through the real path: a decision for design is in the prompt of a TDD run and a plan run, and not
  in the brief of a coding run or in its decision check; a decision for code is in the prompt of a plan
  run, the review of all plans and the coding brief, and not in that of a TDD run.
- An existing decision with no `work` reference is read by all of them.
- "Everything" takes a decision out of "Not pinned", and a run with no scope still reads it.
- A change from everything to a module, and back, leaves the other references as they were.
- A change of only the kinds is accepted; a change of nothing is refused.
- A decision that an open finding names and that becomes "design only": code closes the finding
  (MERIDIAN-223, "it no longer applies").
- A finding of the review of all plans on a TDD about a rule for code only is in the prompt of the run
  that fixes the TDD, with the text of the rule.
- "New decision" from the form to the page of the decision, and then in the prompt of a run.
- The forms, the list and the page of a decision in a rendered screenshot check, wide and narrow.
