# Prompt versions

Status: built with slice 3c (2026-11-25). Owner rulings of 2026-11-25.

## Why

The owner wants to keep more than one version of a prompt later, and to rank the versions
by their results, for example with GEPA. A ranking needs each result to name the exact text
of each prompt file that produced it. Results recorded without that cannot be used later,
so the record starts now.

## What is built now

1. **Frontmatter on each prompt file** (`application/assistants/prompts/*.md`):

   ```yaml
   ---
   description: One decide round of the TDD design. It asks the frontier and writes the decided ones.
   version: 1
   updated: 2026-11-25
   hash: 9f3c0a1b2c3d
   ---
   ```

   - `description`: what the prompt does, in one or two sentences.
   - `version`: a whole number that people give to a version that is kept. Start: 1.
   - `updated`: the date of the last change to the text. Start: the date of the file's last
     commit.
   - These are labels for people. Nothing depends on them, so a forgotten bump does no harm.
   - `hash`: the sha256 of the body (the text after the frontmatter, with no newline at
     the end), first 12 hex characters. The loader reads it and does not calculate it. A
     test of the gate calculates it again and compares it to the body. When you edit the
     body of a prompt, you must also change `hash:`. The test fails and gives the new value.
     The pre-commit hook `prompt-hashes` runs this test when a commit changes a prompt file.
2. **The loader removes the frontmatter** (`_text`), so the model never sees it.
3. **Each run records the prompt files it used** (owner design, 2026-11-25). `_text` caches
   each file once: its body and the `hash` of its frontmatter. A file with no `hash:` stops
   the load with an error that names the file. Each call adds `{file: hash}` to the record
   of the current run, a context variable.
   - Each `start_*` opens the run's record on its first line, so the prompts read when the
     operator presses the button are recorded. The run's task copies the context and writes
     to the same record.
   - A cached verb carries `prompts`: the files read when it was built. Each run that uses
     it adds them to its record. The system prompts that were module constants
     (`STE_SYSTEM` and six more) become cached functions (`ste_system()`).
   - `_Sessions.attempts` puts the record in `usage["prompts"]` before the first turn, so the saved
     run, on success or failure, lists each file used, retry and repair prompts included.
     Example: `{"ste.md": "a1b2c3d4e5f6", "design.md": "9f3c…", "repair.md": "77e0…"}`.
   - A change to the frontmatter only does not change the hash.

## Not built now (the later design)

- **Variants side by side**, for example `design.md` and `design.v3.md`, and a setting that
  selects the active one for each file. Only `_text` changes; the record stays the same.
- **The evaluator for GEPA.** A full drive is about 30 runs, too costly for many candidates.
  The evaluator scores one step, for example one decide round against a fixture, with the
  judge.
- **The review criteria text** comes from the declaration YAML, not from prompt files. Runs
  record the declaration version, which identifies it. GEPA cannot tune it until it is
  recorded the same way.
