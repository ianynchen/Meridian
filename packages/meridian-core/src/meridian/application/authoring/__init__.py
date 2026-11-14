"""The authoring acts: create a document, propose, reject, save, comment, settle (spec §7)."""

from meridian.application.authoring.service import AuthoringService, BlockEdit, ChecksFailed

__all__ = ["AuthoringService", "BlockEdit", "ChecksFailed"]
