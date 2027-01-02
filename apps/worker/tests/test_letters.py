"""What the letter says, and what is done with the sender's answers."""

import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app import letters
from app.letters import Clip, Letter, Video, compose
from app.settings import Settings

SITE = "https://site.test"
PAGES = Path(__file__).parents[2] / "web/lib/i18n/messages"


def video(id, title, *says, failed=None):
    """Its clips are c1, c2…, by what is written at their top."""
    clips = [Clip(f"c{n}", said) for n, said in enumerate(says, start=1)]
    return Video(id, title, clips, failed)


LIVE = video("a1", "Nolwa en live", "Elle a tout perdu", "Le proprio change les serrures")
NOTHING = video("b2", "Le débat du soir", failed="no_speech")


def written(*videos, running=0, language="fr"):
    return compose(list(videos), running=running, language=language, site=SITE)


@pytest.mark.parametrize("videos, language, subject", [
    ([LIVE], "fr", "Tes 2 clips sont prêts"),
    ([video("a1", "Nolwa en live", "Seul")], "fr", "Ton clip est prêt"),
    ([LIVE, NOTHING], "en", "Your 2 clips are ready"),
    ([NOTHING], "fr", "Aucun clip dans « Le débat du soir »"),
    ([video("b2", " ")], "fr", "Ta vidéo n'a pas donné de clip"),
    ([NOTHING, NOTHING], "en", "Your videos gave no clip"),
    ([LIVE], "de", "Tes 2 clips sont prêts"),
])
def test_the_subject_says_what_waits_for_them(videos, language, subject):
    assert written(*videos, language=language).subject == subject


def test_one_video_leads_to_its_page_and_several_to_the_list():
    one = written(LIVE)
    assert f'href="{SITE}/app/jobs/a1"' in one.html and "« Elle a tout perdu »" in one.text
    assert "«\u00a0Elle a tout perdu\u00a0»<br>" in one.html
    several = written(LIVE, NOTHING, running=2)
    assert f'href="{SITE}/app"' in several.html
    assert ("Nolwa en live : 2 clips\n"
            "Le débat du soir : aucun clip. Personne ne parle dans cette vidéo.") in several.text
    # What is still being made comes after what there is to do now.
    for shown in (several.text, several.html):
        assert shown.index("Regarder mes clips") < shown.index("2 autres vidéos sont encore")
    assert "encore en cours" not in one.text


def test_a_video_without_a_clip_is_named_with_its_reason():
    letter = written(NOTHING, running=1)
    assert letter.text.startswith(
        "Aucun clip dans « Le débat du soir »\n\n"
        "Personne ne parle dans cette vidéo. Rien ne t'a été décompté.\n\n"
        f"Voir quoi faire : {SITE}/app/jobs/b2\n\nUne autre vidéo est encore en cours."
    )
    assert "s'est arrêtée avant la fin" in written(video("b2", "Débat", failed="new_code")).text


@pytest.mark.parametrize("language", ["fr", "en"])
def test_the_letter_gives_the_reason_the_page_gives(language):
    page = (PAGES / f"{language}.ts").read_text(encoding="utf-8")
    page = page[page.index("  jobFailure: {"):]
    for code, reason in letters.WORDS[language].reasons.items():
        said = page[page.index(f"\n    {code}: {{"):]
        assert f'title: "{reason}"' in said[: said.index("\n    },")], code


def test_a_title_is_shown_as_it_is_and_never_becomes_a_page():
    letter = written(video("a1", '<a href="https://x.test">Clique</a>  ici', "</p><script>x"))
    assert "<script>" not in letter.html and 'href="https://x.test"' not in letter.html
    assert "&lt;a href=" in letter.html
    # A video without a name, and a clip that says nothing at its top.
    assert written(video("a1", " ", " ")).text.startswith("Ton clip est prêt\n\nRegarder mon clip")
    assert "Ta vidéo : 1 clip" in written(video("a1", "", "Seul"), NOTHING).text


@pytest.mark.parametrize("title, start", [
    ("mot " * 80, "mot mot"), ("x" * 200, "xxx"), ("Seize, " * 20, "Seize, Seize"),
])
def test_a_long_title_ends_between_two_words(title, start):
    shown = written(video("a1", title, "Seul")).text.splitlines()[2]
    assert shown.startswith(start) and len(shown) <= letters.TITLE_LENGTH
    assert shown.endswith(("mot…", "x…", "Seize…"))


def pictured(*names):
    clips = [Clip(name, f"Dit {name}", still=name.encode()) for name in names]
    return Video("a1", "Nolwa en live", clips)


def test_the_first_clips_are_shown_each_leading_to_its_own_page():
    letter = written(pictured("c1", "c2", "c3", "c4"))
    assert letter.stills == (b"c1", b"c2", b"c3")
    for n in (1, 2, 3):
        assert f'src="cid:clip-{n}" alt="« Dit c{n} »"' in letter.html
        assert f'href="{SITE}/app/clips/c{n}"' in letter.html
    assert "cid:clip-4" not in letter.html and "Tes 4 clips" in letter.subject
    # A mailbox that shows no picture has the words, and so has the letter without any.
    assert "« Dit c4 »" in letter.text


def test_the_pictures_of_several_videos_come_after_their_names():
    letter = written(LIVE, pictured("c8", "c9"), NOTHING)
    assert letter.stills == (b"c8", b"c9")
    assert "Nolwa en live\u00a0: 2 clips<br>" in letter.html


def test_every_letter_says_why_and_how_to_stop_them():
    for language in letters.WORDS:
        for videos in ([LIVE], [NOTHING], [LIVE, NOTHING]):
            letter = written(*videos, language=language)
            assert f"{SITE}/app/billing#e-mails" in letter.text
            assert f'href="{SITE}/app/billing#e-mails"' in letter.html


@pytest.fixture
def sender(monkeypatch):
    """The sender's address, which answers what the test wants."""
    sender = SimpleNamespace(asked=[], status=200)

    def answer(request):
        sender.asked.append(request)
        if sender.status is None:
            raise httpx.ConnectError("away")
        return httpx.Response(sender.status, json={"id": "1"})

    monkeypatch.setattr(
        letters.httpx, "AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(answer)),
    )
    return sender


ACCOUNT = SimpleNamespace(
    resend_api_key="key", letters_from="ClipFactory <clips@site.test>", letters_reply_to=""
)


@pytest.mark.asyncio
@pytest.mark.parametrize("status, outcome", [
    (200, "sent"),
    (409, "sent"),  # this letter left already
    (422, "refused"),
    (401, "later"), (403, "later"), (429, "later"), (500, "later"), (None, "later"),
])
async def test_what_the_sender_answers_decides_whether_to_ask_again(sender, status, outcome):
    sender.status = status
    letter = Letter("Sujet", "<p>Bonjour</p>", "Bonjour")
    assert await letters.send(ACCOUNT, "who@example.com", letter, once="over/1/2") == outcome
    [asked] = sender.asked
    assert asked.headers["idempotency-key"] == "over/1/2"
    assert asked.headers["authorization"] == "Bearer key"
    said = json.loads(asked.content)
    assert said == {
        "from": "ClipFactory <clips@site.test>", "to": ["who@example.com"], "subject": "Sujet",
        "html": "<p>Bonjour</p>", "text": "Bonjour",
    }


@pytest.mark.asyncio
async def test_the_pictures_travel_with_the_letter(sender):
    letter = Letter("Sujet", '<img src="cid:clip-1">', "Bonjour", (b"one", b"two"))
    assert await letters.send(ACCOUNT, "who@example.com", letter, once="over/1/2") == "sent"
    assert json.loads(sender.asked[0].content)["attachments"] == [
        {"content": "b25l", "content_type": "image/jpeg", "filename": "clip-1.jpg",
         "content_id": "clip-1"},
        {"content": "dHdv", "content_type": "image/jpeg", "filename": "clip-2.jpg",
         "content_id": "clip-2"},
    ]


@pytest.mark.asyncio
async def test_a_clip_without_a_picture_does_not_hold_the_letter(tmp_path, monkeypatch):
    monkeypatch.setattr(letters.storage, "get_settings", lambda: account(tmp_path))
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "one.jpg").write_bytes(b"still")
    clips = [Clip("c1", "Dit", "clips/one.mp4"), Clip("c2", "Dit", "clips/lost.mp4")]
    [seen] = await letters._with_stills([Video("a1", "Nolwa en live", clips)])
    assert [clip.still for clip in seen.clips] == [b"still", None]


def account(folder="/tmp", **changed):
    given = {"database_url": "postgresql://x@127.0.0.1:1/x", "storage_backend": "local",
             "storage_local_dir": str(folder)}
    return Settings(_env_file=None, **given, **changed)


def test_nobody_is_written_to_until_the_switch_and_the_key_are_there():
    assert not account().writes_letters
    assert not account(letters_for="everyone").writes_letters
    assert not account(resend_api_key="key", letters_for=" ").writes_letters
    everyone = account(resend_api_key="key", letters_for="everyone")
    assert everyone.writes_letters and everyone.accounts_written_to is None
    assert account(letters_for=" a, b ,").accounts_written_to == ["a", "b"]
