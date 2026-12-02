"""Deciding a review: once, with what each verdict needs."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from runtime.db import session
from runtime.models import Review, Run
from runtime.reviews import Decision, ReviewError, decide, final_value


def pending(engine: Engine) -> Review:
    with session(engine) as s:
        s.add(Run(id="wf-1", function="draft_outreach", version="v", model="m", input={}, status="succeeded"))
        s.flush()
        review = Review(run_id="wf-1", function="draft_outreach", proposed={"subject": "Bid invite"})
        s.add(review)
        s.flush()
        s.expunge(review)
        return review


def test_an_edit_is_final_and_cannot_be_decided_again(engine: Engine) -> None:
    review = pending(engine)
    with session(engine) as s:
        r = decide(s, review.id, Decision(verdict="edit", final={"subject": "Invitation to bid"}), "person:1")
        assert (r.status, final_value(r)) == ("edited", {"subject": "Invitation to bid"})
    with session(engine) as s, pytest.raises(ReviewError, match="already decided"):
        decide(s, review.id, Decision(verdict="accept"), "person:1")


def test_each_verdict_needs_what_it_needs(engine: Engine) -> None:
    review = pending(engine)
    with session(engine) as s:
        with pytest.raises(ReviewError, match="needs a reason"):
            decide(s, review.id, Decision(verdict="reject"), "person:1")
        with pytest.raises(ReviewError, match="changes nothing"):
            decide(s, review.id, Decision(verdict="edit", final={"subject": "Bid invite"}), "person:1")
        assert final_value(decide(s, review.id, Decision(verdict="accept"), "judge:j@1")) == {"subject": "Bid invite"}
