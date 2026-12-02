---
description: The subject part of a research session on libraries and built-in parts that already solve a part of the document.
version: 1
updated: 2026-12-02
hash: 568675783894
---
What already solves this: libraries, built-in parts of the language or the platform, and
the dependencies that the project has.

Questions to answer:

- Which part of the work can an installed dependency, a built-in part or a library do?
  When you have a source, look at the dependencies of the project first. Then look at the
  standard library, then at other libraries. With no source, start at the standard
  library and at the libraries that the official documentation of the platform names.
- For each library or outside API that the document can use: what is its current stable
  version? Is the library, or the call that the document needs, deprecated?
- What is the exact package name in its official documentation? A package with a similar
  name can be a hostile copy, so do not take the name from a search result.
- What does it need that the requirements touch: a runtime version, a licence, a limit?
