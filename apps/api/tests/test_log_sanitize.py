"""No address of a customer in the logs: a mark that finds the same person again stands for it."""

import logging

import pytest
from uvicorn.logging import AccessFormatter

from app.log_sanitize import scrub_email_values, short_address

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


def test_a_long_address_makes_a_short_line_in_the_journal(caplog):
    """The server writes a line for each request. An ordinary one is left as it is."""
    journal = logging.getLogger("uvicorn.access.tried")
    journal.addFilter(short_address)
    said = '%s - "%s %s HTTP/%s" %d'
    with caplog.at_level(logging.INFO, logger=journal.name):
        journal.info(said, "127.0.0.1:1", "GET", "/jobs?page=2", "1.1", 200)
        journal.info(said, "127.0.0.1:1", "GET", "/" + "a" * 60_000, "1.1", 404)
        journal.info("nothing to fill in")
        journal.info(said, "127.0.0.1:1", "GET", "/media/a.mp4?exp=17&sig=secret", "1.1", 200)
    show = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)
    ordinary, long, _, film = caplog.records
    assert "/media/a.mp4?exp=17&sig=- HTTP" in show.format(film)
    assert show.format(ordinary) == '127.0.0.1:1 - "GET /jobs?page=2 HTTP/1.1" 200 OK'
    assert len(show.format(long)) < 400 and show.format(long).endswith("404 Not Found")
