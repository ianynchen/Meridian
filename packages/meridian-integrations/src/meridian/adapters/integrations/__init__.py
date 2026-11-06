"""Meridian's outward adapters (ARCHITECTURE §6).

Tradewind (every LLM and agent call), Sextant (ACTUAL architecture) and the
`IssueTracker` port that hands work orders to a tracker.

Scaffold: only the port is declared. Its adapters — GitHub natively, MCP for
Plane and Jira — land with FR-4.1.
"""

from meridian.adapters.integrations.issue_tracker import (
    BackLinks,
    IssueTracker,
    TicketBody,
    TicketHandle,
    TicketStatus,
    WorkOrderRef,
)

__all__ = [
    "BackLinks",
    "IssueTracker",
    "TicketBody",
    "TicketHandle",
    "TicketStatus",
    "WorkOrderRef",
]
