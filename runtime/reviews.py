"""Deciding a review: the one way a draft becomes final. A person, or a judge whose agreement with people has been
measured, accepts, edits or rejects a pending draft. Deciding twice is refused.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel
from sqlmodel import Session, select

from runtime.models import Review, now

Verdict = Literal["accept", "edit", "reject"]
STATUS: dict[Verdict, str] = {"accept": "accepted", "edit": "edited", "reject": "rejected"}


class ReviewError(Exception):
    pass


class Decision(BaseModel):
    verdict: Verdict
    final: dict[str, Any] | None = None  # required for edit: the corrected draft
    reason: str | None = None  # required for reject
    seconds: float | None = None


def decide(s: Session, review_id: uuid.UUID, decision: Decision, reviewer: str) -> Review:
    review = s.exec(select(Review).where(Review.id == review_id).with_for_update()).one_or_none()
    if review is None:
        raise ReviewError(f"no review {review_id}")
    if review.status != "pending":
        raise ReviewError(f"review {review_id} was already decided ({review.status})")
    if decision.verdict == "edit" and decision.final is None:
        raise ReviewError("an edit needs the corrected draft")
    if decision.verdict == "edit" and decision.final == review.proposed:
        raise ReviewError("the edit changes nothing: accept it instead")
    if decision.verdict == "reject" and not (decision.reason or "").strip():
        raise ReviewError("a rejection needs a reason")
    review.status = STATUS[decision.verdict]
    review.final = decision.final if decision.verdict == "edit" else None
    review.reason = decision.reason
    review.seconds = decision.seconds
    review.reviewer = reviewer
    review.decided_at = now()
    s.add(review)
    return review


def final_value(review: Review) -> dict[str, Any] | None:
    """What the decision settled on: the edit, the proposal if accepted, nothing if rejected or pending."""
    if review.status == "edited":
        return review.final
    if review.status == "accepted":
        return review.proposed
    return None
