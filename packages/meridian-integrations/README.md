# meridian-integrations

Meridian's outward adapters (ARCHITECTURE §6): Tradewind for every LLM and
agent call, Sextant for ACTUAL architecture, and the `IssueTracker` port that
turns a work order into a ticket (§5.5, FR-4.1).

Scaffold only. The `IssueTracker` Protocol is declared — it is the extension
point ARCHITECTURE §6 lists, and declaring it fixes the seam before any adapter
exists. Nothing else is here: no GitHub adapter, no MCP adapter, no Tradewind
or Sextant client. Neither Tradewind nor Sextant is published yet, so neither
is declared as a dependency.
