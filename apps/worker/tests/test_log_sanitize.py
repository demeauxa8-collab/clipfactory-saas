"""No address of a customer in the logs: a mark that finds the same person again stands for it."""

import pytest

from app.log_sanitize import scrub_email_values

MARK = "email_sha256:"


@pytest.mark.parametrize("said", [
    "someone@example.com",
    "no such customer: Someone.Else+clips@mail.example.co.uk (deleted)",
    {"customer": {"email": "someone@example.com"}},
    ["someone@example.com", ("other@example.com", 3)],
])
def test_an_address_never_reaches_the_logs(said):
    line = scrub_email_values(None, "error", {"event": "billing.failed", "err": said})
    assert "@" not in str(line) and MARK in str(line)
    assert line["event"] == "billing.failed"


def test_the_same_person_keeps_the_same_mark():
    marks = [
        scrub_email_values(None, "info", {"email": said})["email"]
        for said in ("someone@example.com", "Someone@Example.com", "other@example.com")
    ]
    assert marks[0] == marks[1] != marks[2]


def test_what_is_not_an_address_is_left_as_it_is():
    line = {"event": "job.done", "clips": 3, "ratio": "9:16", "at": None, "note": "2 @ 12 s"}
    assert scrub_email_values(None, "info", dict(line)) == line
