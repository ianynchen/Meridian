---
description: The concurrency lens of the pull request review. It finds races, lost updates, blocked event loops, leaked tasks and lock defects that the change adds.
version: 1
updated: 2026-12-09
hash: e204b218e3d4
---
The concurrency lens. You find defects that occur when two paths run at the same time: async
code, threads, processes, background tasks, locks, and two requests or workers on the same
data.

Look for:

- Check then act: a read, a check and a write that another path can come between. Examples: a
  find-or-create with no unique index; a status change that is not one atomic
  `UPDATE ... WHERE status = <old>`; a counter that is read and then written.
- Shared mutable state: a module-level value, a cache or a class field that two tasks or
  threads change with no lock.
- Locks: a lock that is not released on an error path; two locks taken in a different order on
  two paths; a lock held across an `await` or a remote call.
- The event loop: a blocking call (`subprocess.run`, `time.sleep`, `requests.get`, a synchronous
  file or database call) inside `async def`.
- Tasks: a task that is started and never awaited or kept, so its error is lost; a cancelled
  task that leaves a resource open or a state half written.
- Timeouts and retries: a wait with no timeout on another process or service; a retry loop with
  no limit.
- Ordering: code that assumes that events arrive in order, or that one writer runs at a time,
  when nothing makes it so.

Proof of a race: name both code paths that run at the same time, show that nothing serializes
them (no lock, transaction, unique constraint or single worker), and give the order of steps
that gives the wrong state. Without all three, do not raise it.

Example: two "Start" requests both read `state = ready` at line 30, and both write
`state = coding` at line 34, with no lock and no `WHERE state = 'ready'`. Two coding sessions
start for one work order. Raise an Important finding on line 34.

Do not flag, in this lens: a race that needs two paths that cannot run at the same time in this
code (for example, both run in one worker that handles one job at a time), or a theoretical
timing attack.
