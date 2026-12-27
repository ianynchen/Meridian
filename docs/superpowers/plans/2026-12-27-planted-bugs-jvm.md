# Planted bugs for Java and Kotlin Implementation Plan (MERIDIAN-268, MERIDIAN-269)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the planted-bugs step of the gate works on Java files (PR 1, 268) and on Kotlin files (PR 2, 269), with PIT.

**Architecture:** one adapter file, `development/pit.py`, for the tool, because PIT works on compiled classes and one
module can have both languages. How to get the classes and the class path is a part of its own: `development/jvmbuild.py`
(Maven and Gradle). `run_each` and `Bug` of MERIDIAN-266. No change of the common contract. The build files of the repo do not change.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md`. **Order:** after MERIDIAN-267; Kotlin after Java.

## Global Constraints

- PIT **1.31.1** (`pitest-command-line`) and `pitest-junit5-plugin` **1.2.3**, the current releases on 2026-12-27. Look
  them up again before the build. No local port. Nothing of the paid product Arcmutate.
- An adapter only starts its tool and reads its report. It does not import `coding.py`.
- A report is data that the agent's tests could change: a wrong shape is `NotDone("report", ...)`, never an error.
- No CI test starts the real tool. The live test runs with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested with the real tools on 2026-12-27 (macOS, Java 27, Gradle 9.9.4, Kotlin 2.5.20-Beta1)

1. PIT talks to its child over a Unix socket in `java.io.tmpdir`. In srt it needs `network.allowUnixSockets: [<folder>]`.
   The path of a socket has a limit of about 104 characters on macOS, so the folder must be short.
2. PIT starts with `java -cp <jars> org.pitest.mutationtest.commandline.MutationCoverageReport`; report `mutations.xml` with
   file, line, class, method, status, description. It has no choice by line: the common part keeps only the asked lines.
3. Maven: `mvn dependency:build-classpath`. Gradle: an **init script** (`--init-script`) with one task that prints the class
   folders and the test class path of each module as JSON. It worked on two modules, one Java and one Kotlin.
4. The JUnit platform must be the one of the project. With 1.11.4 from the plugin and 1.13.4 in the project, PIT stops:
   "Coverage generation minion exited abnormally". With the platform of the project it works. Maven does not put
   `junit-platform-launcher` on the class path: take the version of its `junit-platform-commons`.
5. Statuses: `KILLED`, `TIMED_OUT`, `MEMORY_ERROR` caught; `SURVIVED` not caught; `NO_COVERAGE` no test; others left out.
6. Kotlin: PIT 1.31.1 leaves out most code that the compiler makes (data class, `when`, default values, `?.`, `require`).
   24 of 34 bugs were real and caught. False ones that stay:
   - `removed call to kotlin/ResultKt::throwOnFailure`, and `replaced return value` on the line of a `suspend fun`;
   - `removed call to kotlin/jvm/internal/Intrinsics::throwUninitializedPropertyAccessException` (`lateinit`) and the
     `NO_COVERAGE` return on that line;
   - all bugs in an `inline fun`: always `NO_COVERAGE`, because its code is copied to the place of the call.
7. **Do not use `--avoidCallsTo kotlin.jvm.internal`.** It removes the full line, and `a == b` compiles to
   `Intrinsics.areEqual`: all six real bugs of such a line went away.

## Review Focus

- A repo with modules, where the test of one module covers the code of another.
- JUnit 4, JUnit 5 and TestNG in the repo.
- Red tests before a bug: PIT says "tests did not pass without mutation"; a build that does not compile is another reason.
- Two files with the same name in different packages: the path comes from the class, and must be a file of the change.
- A repo with Maven and Gradle files; the wrapper (`mvnw`, `gradlew`) before the program of the system.

### Task 1 (PR 1, MERIDIAN-268): the build part and Java

- [ ] One try in the real sandbox: jars of PIT through the package manager of the repo, the short socket folder, the time.
- [ ] `jvmbuild.py`: for each module its main and test class folders and its test class path, from Maven or Gradle.
- [ ] `pit.py`: `takes` `.java` that is not a test; one run for each module; only the changed classes and their inner classes.
- [ ] `allowUnixSockets` only for this command and only for its own folder.
- [ ] `languages.py`: check that a new `excludedClasses` or a PIT threshold in a build file is not a hole in the gate.
- [ ] Live cases: Maven and Gradle, caught, not caught, no test, a test in another module.
- [ ] Docs, CHANGELOG, core version. Commit.

### Task 2 (PR 2, MERIDIAN-269): Kotlin

- [ ] `takes` also `.kt` below the main source folders.
- [ ] Leave out the false bugs of fact 6, by the description and the method in the report, never by the full line.
- [ ] Live case: the file of the trial (`data class`, `when`, `suspend`, `lateinit`, `inline`, `==`): no false finding, and a
  weak test of `a == b && n > 3` is not caught.
- [ ] Docs, CHANGELOG, core version. Commit.

## Known limits (recorded, not built)

- An `inline fun` gets no planted bugs. Android and Kotlin Multiplatform projects: not tested. Linux: not tested.
