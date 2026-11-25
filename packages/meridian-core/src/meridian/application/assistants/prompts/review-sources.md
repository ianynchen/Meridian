---
description: The rule that tells a review to check the Current Architecture entries against the code.
version: 1
updated: 2026-11-17
hash: d7a3c6d45972
---
Check the entries of the Current Architecture section against the code. When an entry
is not true at the commit, raise a finding on it that cites the file, for example: "The
entry says FastAPI, but services/api/main.py uses Flask at abc123."
