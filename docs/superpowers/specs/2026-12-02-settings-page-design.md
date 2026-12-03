# The settings page

Status: approved by the owner, 2026-12-03 (updated after the RunCoordinator, PR #137, now on `main`).

## Why

Today the owner changes Meridian's settings by editing `meridian.toml` and restarting
`meridian serve`. A restart fails every run in progress (the start-up sweep marks them failed).
The owner wants a Settings page in the portal: see the current settings, change them, save them
to the config file, and have the running service use them at once, with no restart.

## Goals

1. A Settings page in the portal, reached from the main navigation, with the same look and feel
   as the other pages (the house components and styles, `globals.css`).
2. It shows and edits these settings (owner, 2026-12-02: run behaviour plus the safe wiring):
   - run behaviour: `[agents]` `web_lookups`, `research_skip`, `consistency_pass`,
     `rating_pass`, `explain_pass`, `completeness_pass`, `owner_brief_pass`,
     `delete_transcripts`; the verb → profile map (`[agents.verbs]`); the limits of each agent
     type and verb (`[agents.types.<type>]`, `[agents.verbs.<verb>]` limit keys);
     `prompt_chars` and `read_chars`;
   - safe wiring: the model profiles (`[agents.profiles.<name>]`: backend, model, effort), the
     sources (`[[sources]]`: name, path, branch), the scratch folder.
3. It shows, read-only, the operator and the portal origin, with "change in meridian.toml, then
   restart": a wrong value there can lock the owner out of the page that would fix it.
4. Save writes `meridian.toml` with its comments and layout kept, and the running service uses
   the new values for every new run at once, and for every later step of a chain that already
   runs (owner, 2026-12-03, through the RunCoordinator). A run in progress finishes with the
   values it started with.

## Non-goals

- The database settings (`dsn`, the schema): never shown, never sent to the browser, never
  editable (owner, 2026-12-02).
- Sign-in or roles: Meridian has none (brief rule 26: the deployment controls who reaches it).
- A history or undo of settings changes (the file can be kept in version control by the owner).
- Several server instances: Meridian runs one `meridian serve` today.

## Anti-goals

- A save never leaves a half-written or invalid `meridian.toml`: the new text is checked by the
  same reader that `meridian serve` uses before it is written, and it is written atomically.
- A save never fails or changes a run in progress.
- A save never overwrites a hand edit of the file that the page has not seen.

## Approaches

1. **Build a new runner and engine on save, and swap them in (chosen by the owner,
   2026-12-02).** Save checks the edited file with the start's reader, writes it, then builds a
   new engine and runner from it with the start's own code, and calls `RunCoordinator.swap`
   (PR #137): new runs and the later steps of every chain use the new pair; a run in progress
   finishes on the old pair; the coordinator closes the old engine when nothing uses it. One code
   path for start and reload, so no setting can be missed.
2. **One shared settings object that every part reads when it acts.** No second runner, but
   about ten parts change how they read their values, and a missed one keeps an old value
   silently. Not chosen.
3. **Restart the service behind the page.** Least code, but it fails the runs in progress. Not
   chosen.

**File writing:** `tomlkit` (new dependency, owner-approved 2026-12-02) edits `meridian.toml` in
place and keeps its comments and layout; Python's `tomllib` only reads.

## The design

**The API** (in `apps/meridian-api`):
- `GET /settings` → the editable settings as structured JSON (the groups of Goal 2), the
  read-only `operator` and `portal_origin`, and a `version` (a hash of the file's bytes). No
  `dsn`, and no other key of `[database]` or wherever the DSN lives.
- `PUT /settings` with the full editable settings and the `version` the page read →
  1. refuse with 409 "meridian.toml changed since you opened the page" when the file's current
     hash is not `version`;
  2. apply the changes to the file's `tomlkit` document (only the keys of Goal 2; the request
     cannot name `dsn`, `operator` or `portal_origin`: 400);
  3. check the new text with the same reader that `meridian serve` uses (`load_config` on the new
     text): a `ConfigError` is a 400 with its message, and nothing is written;
  4. write the file atomically (a temp file in the same folder, then rename);
  5. build the new engine and runner from the new config with the start's own code, and swap
     them in (below);
  6. return the new settings and `version`.
- One save at a time (a lock in the process).

**The swap.** The code in `serve.py` that builds the engine and the runner from a
`MeridianConfig` moves into one function that the start and the save both call. After the file
is written, the save builds the new pair with it and calls `coordinator.swap(runner, close)`. The
coordinator (PR #137) does the rest: later steps read the current runner, a run in progress
finishes on its runner, the old engine closes when no pin, chain or run uses it, and shutdown
waits for every runner. Things built once that the settings do not change (the store, Binnacle,
the declaration, the service) are shared, not rebuilt (`swap` asserts the same service).

**What the page edits, by layer (my calls, from the builder check of 2026-12-02).**
- The page edits the file's own values at each layer: `[agents]`, each `[agents.types.<type>]`
  (including its `profile`), each `[agents.verbs.<verb>]` and the `[agents.verbs]` map. Next to
  each field it shows the value in effect and where it comes from, for example "in effect: opus
  (from type reviewer)". A save never flattens the layers into one entry for each verb.
- A limit has three states: a number, "no limit" (`"none"`), or "not set" (the layer below
  applies). A save with no edit leaves the file byte for byte as it was.
- The shared `[agents]` limits (`time_cap_seconds`, `tool_calls`, `max_attempts`,
  `input_tokens`, `output_tokens`, `prompt_chars`, `read_chars`) are on the page. The
  `allowed_tools` and `tools` tables stay in the file as they are; the page does not show them.
- A profile row has its `api_key_file` path (the path only, never the key's content).
- The reader wins: a source path that has no Git repository is refused with the reader's
  message, and nothing is written.
- A `meridian.toml` that is a symlink: the save writes the file that the link points to, so the
  link stays.

**The page** (in `apps/meridian-web`): `src/app/settings/page.tsx`, a "Settings" item in
`Nav.tsx`. Sections with the house styles:
- Agents: switches for the passes, `web_lookups`, `delete_transcripts`; a select for
  `research_skip` (ask, rule, assisted); `prompt_chars`, `read_chars`.
- Profiles: one row for each profile (backend, model, effort); add and remove a profile.
- Verbs: the profile of each verb; the limits of each agent type and verb (empty = not set).
- Sources: name, path, branch; add and remove.
- Folders: the scratch folder.
- Read-only: operator, portal origin, with "Change these in meridian.toml, then restart
  meridian serve."
- Save, with the API's message on a 400 or 409, and "Saved. New runs use these settings; runs in
  progress keep the settings they started with." on success.

**What the owner sees on a mistake.** A bad value (for example an unknown profile name for a
verb, a limit of -1, a `research_skip` typo, a source path with no Git repository) gives the
reader's own message, and the file does not change.

## Tests (each through the real path)

- `GET /settings` holds no DSN (also not in any nested value) and holds `operator` and
  `portal_origin` read-only.
- A save of one changed value keeps every comment and the layout of the file (a fixture file with
  comments; compare the text outside the changed line).
- A save with an invalid value is a 400 with the reader's message, and the file's bytes do not
  change.
- A save after a hand edit of the file is a 409, and the hand edit stays.
- A request that names `dsn`, `operator` or `portal_origin` is a 400.
- After a save that turns `web_lookups` off, a new run gets no web; a run that started before the
  save keeps its web; the next step of a chain that started before the save gets no web (fake
  engine).
- A save with no edit leaves the file byte for byte as it was; a limit set to "no limit" writes
  `"none"`, and "not set" removes the key.
- After a save that changes a verb's profile, a new session uses the new profile.
- Shutdown after a swap waits for the old runner's runs.
- The page renders the groups and the read-only fields, and Save sends the edited settings and
  the version (vitest).

## Order of work

PR #137 (the RunCoordinator) is on `main` (59c51cd). The file part (the API's `GET` and `PUT`
with the `tomlkit` writer and the reader's check, and the page) and the swap (the shared build
function and the call to `coordinator.swap` after a save) are built on one branch, in one PR.

## Left to the builder

- The JSON shape of the settings (it follows the groups of Goal 2).
- How a removed profile that a verb still names is reported (the reader's own error is fine).
- The exact form controls within the house components.
