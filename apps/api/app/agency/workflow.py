"""The single authority for library workflow transitions."""

from typing import Literal

WorkflowStatus = Literal[
    "new", "shortlisted", "approved", "changes_requested", "delivered", "published", "rejected"
]
TRANSITIONS = {
    "new": frozenset({"shortlisted", "approved", "changes_requested", "rejected"}),
    "shortlisted": frozenset({"new", "approved", "changes_requested", "rejected"}),
    "approved": frozenset({"changes_requested", "delivered", "published", "rejected"}),
    "changes_requested": frozenset({"shortlisted", "approved", "rejected"}),
    "delivered": frozenset({"approved", "changes_requested", "published"}),
    "published": frozenset(),
    "rejected": frozenset({"new", "shortlisted"}),
}


def can_transition(old: str, new: str) -> bool:
    return old in TRANSITIONS and (old == new or new in TRANSITIONS[old])
