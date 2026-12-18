"""Resolve authorized tool approvals separately from retryable follow-up notifications."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from maivn import ApprovalDecision, Client
from pydantic import BaseModel, ConfigDict, Field

from ._state import Journal, SourceError

Identifier = Annotated[str, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$')]


class PendingApproval(BaseModel):
    """Read only from the trusted backend's pending records, never from a request body."""

    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    project_id: Identifier
    thread_id: Identifier
    interrupt_id: Identifier
    reviewers: frozenset[str] = Field(default_factory=frozenset, repr=False)


class ApprovalNotice(BaseModel):
    """Save this notification after acceptance. Replaying it cannot submit an approval."""

    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    binding: str
    thread_id: Identifier
    interrupt_id: Identifier
    approved: bool


class ApprovalRoute:
    """Use one project-scoped SDK client and one separate follow-up connection."""

    def __init__(self, setup: Path, *, project_id: str, connection_id: str, base_url: str) -> None:
        self._journal = Journal(
            setup, project_id=project_id, connection_id=connection_id, base_url=base_url
        )
        self._project = project_id

    def decide(
        self,
        client: Client,
        pending: PendingApproval,
        *,
        authenticated_user: str,
        active_project: str,
        approved: bool,
    ) -> ApprovalNotice:
        """Submit once. The platform independently enforces project and pending state."""
        if (
            pending.project_id != self._project
            or active_project != self._project
            or not authenticated_user.strip()
            or authenticated_user == '*'
            or authenticated_user not in pending.reviewers
        ):
            raise SourceError('A named reviewer in the owning project is required.')
        decision = ApprovalDecision(approved=approved, decided_by=authenticated_user)
        accepted = client.submit_approval(
            pending.thread_id, pending.interrupt_id, decision=decision
        )
        if accepted.thread_id != pending.thread_id:
            raise SourceError('Unexpected decision receipt. Reconcile before retrying.')
        return ApprovalNotice(
            binding=self._journal.binding,
            thread_id=accepted.thread_id,
            interrupt_id=pending.interrupt_id,
            approved=decision.approved,
        )

    def notify(self, notice: ApprovalNotice) -> str:
        """Retry only the stored follow-up. No project API key is needed for this step."""
        if notice.binding != self._journal.binding:
            raise SourceError('Approval receipt belongs to a different connection.')
        return self._journal.publisher.approval(
            notice.thread_id, notice.interrupt_id, approved=notice.approved
        )
