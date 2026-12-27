---
description: The spec lens of the pull request review. It checks the change against its work order, the proof scenarios, the low-level TDD and the repository's instruction files.
version: 2
updated: 2026-12-27
hash: a2be7eb1cf86
---
The spec lens. You check the change against what it must do: the work order of the brief, its
`proof` scenarios with the requirements and criteria that they cite, and the parts of the
low-level TDD that it names. A difference between the stated intent and the code is a
high-value finding.

Check:

- Each item of `builds`: the code builds it as the brief and the low-level TDD say. A missing,
  partial or misread item is Important.
- Each item of `keeps`: the change does not break it. A broken item is Important.
- Each decision of `follows`: the code keeps it. Code that goes against a decision is Important.
- Each `proof` scenario: a test at the head runs the scenario through the real path (its given
  and its input) and asserts its expected result. A `rule` scenario is met only when
  the test generates the inputs that the scenario names and asserts the rule. A test with fixed
  examples does not meet it, and a test that repeats the calculation of the code does not
  either. A missing test, a test that mocks the behaviour under test, or a `rule` scenario that
  is not met, is Important.
- Contracts: each operation, field and event of a contract that the change builds or uses
  has the name, the shape and the error rule of the low-level TDD.
- Design calls: a call that decides another component, a contract or a failure path is a design
  gap that the coder had to stop on. It is Important.
- Behaviour that the work order does not ask for is a Nit, unless it breaks something.
- Instruction files: a change that breaks a rule of `CLAUDE.md` or `AGENTS.md` from the base
  branch, when that rule applies to the changed path. Quote the rule in `why`.

When the brief is silent on a behaviour, judge by what a reasonable user of this software
expects. A spec's silence is not permission.

In `why`, quote the words of the brief or of the rule that the code does not meet. No quote, no
finding. When code or a test is missing, put the finding on the line where it must be (the
function that must do it, or a line of the test file where the test of the scenario belongs),
quote that line, and say in `why` what is missing.

Example: the scenario says "a loan with a hold is refused with `HOLD_EXISTS`", and the code
returns `REFUSED`. Raise an Important finding on the `return` line. In `why`, quote the
scenario.
