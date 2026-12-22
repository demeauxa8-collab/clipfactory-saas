"""Edits recovered from word alignment. Every transcript here is generated."""

import json
import random

import pytest

from app.refmine.alignment import align, atoms, exact_runs
from app.refmine.caption_fetch import CaptionReader, CaptionStop, Pace, pick_track
from app.refmine.episodes import EpisodeLink, candidate_links, linked_ids
from app.refmine.pairing import PairQueue
from app.refmine.ranking import with_terciles
from app.refmine.recipe_stats import compare_recipes, distinct, same_episode
from app.refmine.recipes import (
    ReplayCurve,
    ReplayPoint,
    features,
    replay_percentile,
    restore_trailer_line,
)
from app.refmine.store import ResearchStore
from app.refmine.subtitles import TimedToken

STEP = 0.4


def _episode(n=3000, seed=1):
    rng = random.Random(seed)
    vocabulary = [f"mot{k}" for k in range(400)]
    return [TimedToken(rng.choice(vocabulary), k * STEP) for k in range(n)]


def _cut(episode, *ranges, noise=0.0, speed=1.0, seed=2):
    """A clip made of episode word ranges [a, b) in the given order."""
    rng = random.Random(seed)
    clip, t = [], 0.0
    for a, b in ranges:
        for k in range(a, b):
            text = "autre" if rng.random() < noise else episode[k].text
            clip.append(TimedToken(text, t))
            t += STEP / speed
    return clip


def _ranges(result):
    return [(s.first_atom, s.last_atom + 1) for s in result.segments]


def test_single_extract_is_one_segment():
    ep = _episode()
    result = align(_cut(ep, (500, 600)), ep)
    assert _ranges(result) == [(500, 600)]
    assert result.coverage == 1.0 and result.boundaries == ()
    row = features(result, 40, 1200)
    assert not row["end_first"] and row["jumps"] == 0 and row["moments"] == 1
    assert row["position"] == pytest.approx(500 * STEP / 1200, abs=0.001)


def test_teaser_from_later_replayed_in_full():
    ep = _episode()
    result = align(_cut(ep, (590, 602), (500, 610)), ep)
    assert _ranges(result) == [(590, 602), (500, 610)]
    row = features(result, 49, 1200)
    assert row["end_first"] and row["teaser_outcome"] == "replayed"
    assert row["teaser_s"] == pytest.approx(12 * STEP, abs=0.3)
    assert row["body_jumps"] == 0 and row["jumps"] == 1
    assert row["clip_order"] == "2 > 1"


@pytest.mark.parametrize(
    "body, outcome",
    [
        ((500, 580), "stops_before"),
        ((500, 590, 602, 640), "resumed"),
        ((500, 560, 640, 690), "passed_without_it"),
    ],
)
def test_teaser_never_replayed(body, outcome):
    ep = _episode()
    parts = list(zip(body[::2], body[1::2], strict=True))
    row = features(align(_cut(ep, (590, 602), *parts), ep), 45, 1200)
    assert row["end_first"] and row["teaser_outcome"] == outcome


def test_forward_cuts_moments_and_skipped_seconds():
    ep = _episode()
    result = align(_cut(ep, (500, 540), (550, 600), (1500, 1540)), ep)
    assert [b.kind for b in result.boundaries] == ["forward", "forward"]
    assert [b.skipped_words for b in result.boundaries] == [10, 900]
    row = features(result, 52, 1200)
    assert row["moments"] == 2 and row["jumps"] == 2 and not row["end_first"]
    assert row["skipped_s"] == pytest.approx(910 * STEP, abs=0.5)


def test_recognition_errors_do_not_invent_cuts_and_lower_coverage():
    ep = _episode()
    result = align(_cut(ep, (500, 700), noise=0.05), ep)
    assert result.boundaries == ()
    assert 0.7 <= result.coverage < 1


def test_speed_up_is_measured_not_read_as_cuts():
    ep = _episode()
    result = align(_cut(ep, (500, 700), speed=1.2), ep)
    assert result.speed == pytest.approx(1.2, abs=0.03) and result.boundaries == ()


def test_removed_pause_is_not_a_jump():
    ep = _episode()
    paused = [TimedToken(t.text, t.start_s + (2.0 if k >= 550 else 0)) for k, t in enumerate(ep)]
    result = align(_cut(paused, (500, 600)), paused)
    assert [b.kind for b in result.boundaries] == ["tightened"]
    assert features(result, 40, 1200)["jumps"] == 0


def test_unrelated_transcripts_do_not_match():
    assert align(_cut(_episode(seed=9), (0, 150)), _episode()).coverage < 0.1


def test_common_phrase_elsewhere_is_ignored():
    ep = _episode()
    ep[2000:2005] = [TimedToken(ep[540 + k].text, ep[2000 + k].start_s) for k in range(5)]
    result = align(_cut(ep, (500, 600)), ep)
    assert _ranges(result) == [(500, 600)]


def test_words_heard_differently_at_the_end_of_a_line_stay_with_that_line():
    ep = _episode()
    clip = _cut(ep, (590, 606), (500, 560))
    clip[11] = TimedToken("autre", clip[11].start_s)
    clip[13] = TimedToken("ailleurs", clip[13].start_s)
    result = align(clip, ep)
    assert _ranges(result) == [(590, 606), (500, 560)]
    assert features(result, 30, 1200)["teaser_s"] == pytest.approx(16 * STEP, abs=0.3)


def test_a_word_doubled_at_a_join_is_not_a_cut():
    ep = _episode()
    clip = _cut(ep, (500, 550), (549, 600))
    assert align(clip, ep).boundaries == ()


def test_first_line_taken_from_the_trailer_is_put_back_where_it_was_said():
    ep = _episode()
    for k in range(12):  # the episode opens with its own later line
        ep[10 + k] = TimedToken(ep[900 + k].text, ep[10 + k].start_s)
    result = align(_cut(ep, (10, 22), (800, 880)), ep)
    ep_atoms = atoms(ep)
    # The aligner may pick either copy; the measured recipe must be the same.
    placed, _ = restore_trailer_line(result, ep_atoms)
    row = features(placed, 37, 1200)
    assert row["end_first"] and row["teaser_outcome"] == "stops_before"
    assert row["teaser_from_later_s"] == pytest.approx(100 * STEP, abs=2)


def test_loop_back_to_the_first_line():
    ep = _episode()
    # Ends right where the opening line starts in the episode.
    row = features(align(_cut(ep, (590, 602), (500, 590)), ep), 41, 1200)
    assert row["loops_to_start"]


def test_atoms_skip_sound_tags_and_runs_are_maximal():
    tokens = [TimedToken(w, k) for k, w in enumerate(["[Musique]", "j'ai", "tout", "vu", "ici"])]
    clip = atoms(tokens)
    assert [a.text for a in clip] == ["j", "ai", "tout", "vu", "ici"]
    assert [(r.clip, r.source, r.length) for r in exact_runs(clip, clip, 4)] == [(0, 0, 5)]


def test_replay_percentile_against_same_shape_spans():
    points = [ReplayPoint(k * 10, k * 10 + 10, 1.0 if k in (0, 50) else 0.1) for k in range(100)]
    curve = ReplayCurve(points)
    assert curve.mean([(495, 505)]) == pytest.approx(0.55)
    assert curve.percentile([(500, 510)]) > 0.95
    assert curve.percentile([(700, 710)]) == pytest.approx(0.5, abs=0.05)
    assert curve.percentile([(0, 10)]) is None  # the opening always scores high


def test_replay_of_two_moments_is_weighted_by_their_length():
    ep = _episode()
    points = [ReplayPoint(k * 12, k * 12 + 12, 1.0 if k == 40 else 0.1) for k in range(100)]
    peak = 480  # seconds
    a = int(peak / STEP) + 2
    alone = align(_cut(ep, (a, a + 20)), ep).segments
    both = align(_cut(ep, (a, a + 20), (2500, 2520)), ep).segments
    curve = ReplayCurve(points)
    assert replay_percentile(curve, alone) > 0.95
    assert 0.6 < replay_percentile(curve, both) < 0.85


def _video(vid, title, seconds, day, channel="UCa", description=""):
    return {
        "video_id": vid,
        "channel_id": channel,
        "title": title,
        "duration_s": seconds,
        "published_at": f"2026-10-{day:02d}T10:00:00Z",
        "description": description,
    }


def test_candidate_links_by_description_then_rare_title_words():
    assert linked_ids("voir https://youtu.be/abcdefghijk?t=3 #x", "") == ["abcdefghijk"]
    assert linked_ids("https://youtube.com/shorts/abcdefghijk") == []
    videos = {
        v["video_id"]: v
        for v in [
            _video("ep1", "Émission 1 : Zorabel raconte son usine", 3600, 1),
            _video("ep2", "Émission 2 : Quimper et la mer", 3600, 5),
            _video("abcdefghijk", "Autre chaîne", 3600, 2, channel="UCb"),
            _video("s1", "Zorabel : son usine a brûlé", 40, 3),
            _video("s2", "Rien à voir", 40, 3, description="youtu.be/abcdefghijk"),
        ]
    }
    links = candidate_links([videos["s1"], videos["s2"]], videos)
    assert [(k.short_id, k.episode_id, k.method) for k in links] == [
        ("s1", "ep1", "title"),
        ("s2", "abcdefghijk", "description"),
    ]


def test_queue_balances_tiers_caps_channels_and_drops_failing_ones():
    rows, links = {}, []
    for c in range(3):
        for k in range(6):
            sid = f"c{c}s{k}"
            tier = "top" if k % 2 else "bottom"
            rows[sid] = {"channel_id": f"c{c}", "tier": tier, "score_quantile": 0.9 * (k % 2)}
            links.append(EpisodeLink(sid, f"c{c}e", "title", 0.5, 1))
    queue = PairQueue(rows, links, per_channel=4)
    seen = {f"c{c}": 0 for c in range(3)}
    while (link := queue.next()) is not None:
        channel = rows[link.short_id]["channel_id"]
        seen[channel] += 1
        queue.report(link, channel != "c0")
    assert seen == {"c0": 2, "c1": 4, "c2": 4}
    assert queue.totals == {"top": 4, "bottom": 4}


def test_terciles_are_taken_inside_each_niche():
    rows = [{"niche": n, "score": k + shift} for n, shift in (("a", 0), ("b", 9)) for k in range(9)]
    tiers = [r["tier"] for r in with_terciles(rows)]
    assert tiers == (["bottom"] * 3 + ["middle"] * 3 + ["top"] * 3) * 2


class _Answer:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body


class _Extractor:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    def extract_info(self, url, download, process):
        assert not download
        self.calls.append(url)
        if self.fail_on and self.fail_on in url:
            raise RuntimeError("HTTP Error 429: Too Many Requests")
        return {
            "duration": 30,
            "language": "fr",
            "automatic_captions": {"fr-orig": [{"ext": "json3", "url": "https://example.com/c"}]},
            "heatmap": [{"start_time": 0, "end_time": 1, "value": 0.5}],
        }

    def urlopen(self, url):
        return _Answer(b'{"events": []}')


def test_reader_asks_once_and_stops_for_good_at_the_first_refusal(tmp_path):
    client = _Extractor(fail_on="bad")
    reader = CaptionReader(tmp_path, extractor=client)
    assert reader.fetch("one").status == "ok"
    assert reader.fetch("one").replay == ((0.0, 1.0, 0.5),)
    assert len(client.calls) == 1
    with pytest.raises(CaptionStop):
        reader.fetch("bad")
    again = CaptionReader(tmp_path, extractor=client)
    assert again.fetch("one").status == "ok"  # still served from disk
    with pytest.raises(CaptionStop, match="stopped_earlier"):
        again.fetch("two")
    assert len(client.calls) == 2


def test_reader_allowance_counts_every_video(tmp_path):
    reader = CaptionReader(tmp_path, allowance=1, extractor=_Extractor())
    reader.fetch("one")
    with pytest.raises(CaptionStop, match="allowance"):
        reader.fetch("two")


def test_pace_leaves_four_to_eight_seconds():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s

    pace = Pace(clock=lambda: now[0], sleep=sleep, seed=1)
    for _ in range(5):
        pace.wait()
    assert len(slept) == 4 and all(4 <= s <= 8 for s in slept)


def test_translated_or_foreign_tracks_are_refused():
    entry = {"ext": "json3", "url": "https://example.com/c?tlang=fr"}
    assert pick_track({"automatic_captions": {"fr": [entry]}}, "fr") is None
    good = {"ext": "json3", "url": "https://example.com/c"}
    assert pick_track({"language": "en", "automatic_captions": {"fr": [good]}}, "fr") is None
    assert pick_track({"automatic_captions": {"fr": [good]}}, "fr") == ("fr", good["url"])


def test_recipes_round_trip(tmp_path):
    store = ResearchStore(tmp_path / "base.sqlite")
    row = {
        "short_id": "s",
        "episode_id": "e",
        "version": "v",
        "accepted": True,
        "coverage": 0.9,
        "niche": "n",
        "tier": "top",
        "score": 0.8,
        "score_quantile": 0.9,
        "features": {"jumps": 2},
        "segments": [],
        "boundaries": [],
        "replay_percentile": None,
    }
    store.save_recipe(row)
    store.save_recipe({**row, "short_id": "t", "accepted": False})
    store.save_episode_links([EpisodeLink("s", "e", "title", 0.5, 2)])
    store.save_replay_curve("e", [(0, 1, 0.5)])
    assert [r["short_id"] for r in store.recipes("v")] == ["s"]
    assert store.recipes("v")[0]["features"] == {"jumps": 2}
    assert len(store.recipes("v", accepted_only=False)) == 2
    assert json.loads(store.db.execute("SELECT points FROM replay_curves").fetchone()[0])


def _row(channel, tier, *, end_first=False, jumps=0, episode="e", ranges=((0, 30),), replay=None):
    return {
        "channel_id": channel,
        "tier": tier,
        "episode_id": episode,
        "short_duration_s": 40,
        "replay_percentile": replay,
        "segments": [{"source_start": a, "source_end": b} for a, b in ranges],
        "features": {
            "end_first": end_first,
            "teaser_outcome": "replayed" if end_first else None,
            "teaser_s": 3.0 if end_first else None,
            "jumps": jumps,
            "backward_jumps": int(end_first),
            "moments": 1,
            "loops_to_start": False,
            "position": 0.4,
            "unmatched_head_s": 0,
            "unmatched_tail_s": 0,
            "speed": 1.0,
            "tightened_pauses": 0,
            "skipped_s": 0,
            "source_span_s": 40,
            "compression": 1.0,
        },
    }


def test_channel_habit_is_not_mistaken_for_a_tier_effect():
    # Channel A always teases and mostly wins; channel B never does and mostly loses.
    rows = [_row("A", "top", end_first=True, replay=0.9) for _ in range(9)]
    rows += [_row("A", "bottom", end_first=True, replay=0.9)]
    rows += [_row("B", "bottom", replay=0.9) for _ in range(9)] + [_row("B", "top", replay=0.9)]
    result = compare_recipes(rows)
    teaser = result["binary"]["opens_with_a_later_line"]
    assert teaser["top"] == [9, 10] and teaser["bottom"] == [1, 10]
    assert teaser["p_fisher"] < 0.01 and teaser["p_within_channel"] == 1.0
    assert result["replay_vs_chance"]["p_sign_test_vs_half"] < 0.001


def test_same_episode_shapes_and_shared_moments():
    rows = [
        _row("A", "top", end_first=True, jumps=1),
        _row("A", "bottom", jumps=0, ranges=((10, 40),)),
        _row("A", "bottom", jumps=0, episode="f"),
    ]
    result = same_episode(rows)
    assert result["same_episode"] == {
        "pairs": 1,
        "different_shape": 1,
        "share_a_moment": 1,
        "episodes": 1,
    }
    assert result["same_channel_other_episode"] == {"pairs": 2, "different_shape": 1}


def test_the_same_edit_posted_twice_counts_once():
    a = {**_row("A", "top", ranges=((0, 30), (50, 60))), "views": 10}
    b = {**_row("A", "bottom", ranges=((0.4, 30), (50, 60.3))), "views": 90}
    c = {**_row("A", "bottom", ranges=((50, 60), (0, 30))), "views": 5}
    assert distinct([a, b, c]) == [b, c]
