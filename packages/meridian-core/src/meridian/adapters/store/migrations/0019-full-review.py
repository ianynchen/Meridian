"""`review_request.reason` gains `full`: the owner asks for a full review (design-review-loop
§4). The rollback's CHECK is `NOT VALID`, as 0006, so a database that holds a `full` request
can still roll back."""

from yoyo import step

__depends__ = {"0018-run-item"}

steps = [
    step(
        "ALTER TABLE review_request DROP CONSTRAINT review_request_reason_check"
        "; ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check"
        " CHECK (reason IN ('save','rejection','deferral','requested','parent_changed','full'))",
        "ALTER TABLE review_request DROP CONSTRAINT review_request_reason_check"
        "; ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check"
        " CHECK (reason IN ('save','rejection','deferral','requested','parent_changed'))"
        " NOT VALID",
    ),
]
