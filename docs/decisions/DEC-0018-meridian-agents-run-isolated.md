---
id: "DEC-0018"
title: "Meridian's agents run isolated: Claude only in milestone 1"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, concept:bootstrap]
---

# DEC-0018 — Meridian's agents run isolated: Claude only in milestone 1

## Context

The milestone-1 design has an anti-goal: no agent can read or write the
owner's repositories or files. The design first claimed that this held. The
review showed that it did not:

- **Claude.** Tradewind turns off Claude's built-in tools (`tools=[]`) but
  does not set `setting_sources`, and the Claude SDK says: "When `None`, all
  sources are loaded." So each turn loads the owner's `~/.claude` settings,
  with their plugins, hooks and MCP servers. A tool that the settings already
  allow does not reach Tradewind's permission broker.
- **Codex.** The `read-only` sandbox stops writes but allows reads of any
  file, and a Codex turn loads `~/.codex/config.toml` with its MCP servers.

## Decision

The owner's ruling (2026-11-16): "A" (Claude only in milestone 1, fully
isolated).

1. **Tradewind gains an option** that starts Claude with
   `setting_sources=[]`, the SDK's isolation mode: no user or project
   settings, plugins, hooks or MCP servers (Tradewind 0.14, a separate PR
   before Meridian's slice 1). Nothing edits `~/.claude`.
2. **Every Meridian agent turn** uses that option, keeps the built-in tools
   off, uses a deny-all permission broker, and runs in a fresh, empty folder
   outside any Git repository.
3. **A live test** asks the agent to read a known file and shows that it
   cannot.
4. **Codex is not used for Meridian's agents** until Tradewind can isolate it
   in the same way.

## Reasoning

This makes the anti-goal true and tested for the one engine that milestone 1
needs, with no change to the owner's own settings. The deny-all broker is a
second layer under the isolation.

## Options considered

- **Claude isolated, and Codex with a written limit** ("Codex can read
  files"). Not adopted: the anti-goal would be false for Codex.
- **No change, document the real behaviour.** Not adopted: the owner's
  plugins, hooks and MCP servers would run inside every Meridian turn.

## Consequences

- Meridian pins Tradewind 0.14.
- The design's engine choice is Claude with the subscription login.

## Revisit triggers

- Tradewind can isolate Codex (no user config, no file reads): Codex can be
  offered again.
