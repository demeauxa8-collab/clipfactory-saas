#!/usr/bin/env python3
"""Hooks and editing lab (v2): plan with an LLM, then render offline in three versions.

  plan    per clip: audio-refined word clock, hook-first opening (start, teaser, rule),
          replacement moment when no opening is possible, five hooks and a tournament.
          Paid calls go through the shared cost ledger; answers are cached by content.
  render  per clip: v1 (the effects lab as it is, without logo), v2 without teaser,
          v2 with the teaser when the rule chooses it. Blind page, mapping kept apart.

Manifest (private, outside Git): list of {id, source, transcript, speaker, v1_hook_text,
selection: {first_word, last_word, payoff_word_ids, framing, center_x}}. Every cut is a
word ID or a measured silence between two word IDs; no model-provided second is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from app.models import Transcript, TranscriptSentence, TranscriptWord
from app.pipeline.effects.acoustic import (
    SilenceRules,
    decode_mono,
    envelope,
    extend_over_sound,
    find_silences,
    refine_word_clock,
    removed_energy_ok,
    threshold_db,
)
from app.pipeline.effects.faces import FaceBox, FaceSampler, LocalFaceDetector
from app.pipeline.effects.hookwriter import (
    HookContext,
    generate_candidates,
    layout_lines,
    tournament,
)
from app.pipeline.effects.moments import alternative_moment
from app.pipeline.effects.opening import plan_opening
from app.pipeline.effects.overlays import make_hook_pill, make_hook_title
from app.pipeline.effects.phrases import build_phrases, punctuation_marks
from app.pipeline.effects.punch import PayoffWindow, plan_punches
from app.pipeline.effects.qc import measure_face_containment, measure_word_boundaries
from app.pipeline.effects.render import compile_lab_edit, probe_source, render_lab_variant
from app.pipeline.effects.render_v2 import caption_words_for, render_v2
from app.pipeline.effects.review_v2 import write_blind_review_v2
from app.pipeline.effects.rhythm import (
    ZoomWindow,
    boundaries,
    contained,
    plan_ruptures,
    project_face,
)
from app.pipeline.effects.settings import EffectsSettings
from app.pipeline.effects.settings_v2 import HooksLabSettings
from app.pipeline.effects.timing import WordSelection, plan_timing
from app.refmine.budget import CostLedger
from app.refmine.openrouter import OpenRouterClient, load_api_key

FILLERS = frozenset({"euh", "heu", "hum", "hmm", "bah", "ben"})


def load_transcript(path: str) -> Transcript:
    data = json.loads(Path(path).read_text())
    return Transcript(
        data["text"],
        [TranscriptWord(**w) for w in data["words"]],
        language=data.get("language"),
        sentences=[TranscriptSentence(**s) for s in data.get("sentences", [])],
    )


# -- paid JSON chat with a content cache ------------------------------------------------------
class CachedChat:
    def __init__(self, client: OpenRouterClient, model: str, cache: Path) -> None:
        self.client, self.model, self.cache_path = client, model, cache
        self.cache = json.loads(cache.read_text()) if cache.is_file() else {}
        self.cost = 0.0

    def __call__(self, *, system: str, user: str, schema: dict, item: str, stage: str) -> dict:
        key = hashlib.sha256(
            json.dumps([self.model, stage, system, user, schema], sort_keys=True).encode()
        ).hexdigest()
        if key in self.cache:
            return self.cache[key]
        temperature = {"hook_writer": 0.8, "hook_judge": 0.0}.get(stage, 0.2)
        result = self.client.chat(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            stage=stage,
            item=item,
            reserve_usd=0.06 if stage == "moment_replacement" else 0.02,
            response_schema=schema,
            max_tokens=4000,
            temperature=temperature,
            reasoning_effort="low",
        )
        self.cost += result.cost_usd
        text = result.content.strip()
        if text.startswith("```"):
            text = text.strip("`")
            text = text[text.find("{") :]
        data = json.loads(text)
        self.cache[key] = data
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False))
        return data


# -- planning ---------------------------------------------------------------------------------
class WhisperGapVerifier:
    """Second, local transcription of a span about to be cut (no model-provided seconds:
    it only vetoes a cut). Words whose middle falls inside the span count as inside."""

    def __init__(self, ffmpeg: str, model: str, language: str = "fr", context_s: float = 0.4):
        import mlx_whisper  # Apple Silicon only; the lab runs on the studio

        self._whisper = mlx_whisper
        self._ffmpeg, self._model, self._language, self._context = (
            ffmpeg,
            model,
            language,
            context_s,
        )
        self.calls = 0

    def words_inside(self, source: str, start_s: float, end_s: float) -> list[str]:
        import subprocess
        import tempfile

        begin = max(0.0, start_s - self._context)
        with tempfile.NamedTemporaryFile(suffix=".wav") as wav:
            subprocess.run(
                [
                    self._ffmpeg,
                    "-v",
                    "error",
                    "-y",
                    "-ss",
                    f"{begin:.3f}",
                    "-t",
                    f"{end_s - begin + self._context:.3f}",
                    "-i",
                    source,
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    wav.name,
                ],
                check=True,
            )
            result = self._whisper.transcribe(
                wav.name,
                path_or_hf_repo=self._model,
                language=self._language,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
        self.calls += 1
        inside = []
        for segment in result.get("segments", []):
            for word in segment.get("words", []):
                middle = begin + (word["start"] + word["end"]) / 2
                if start_s <= middle <= end_s:
                    inside.append(word["word"].strip())
        return inside


def refine_clock(
    row: dict, transcript: Transcript, first: int, last: int, settings, verifier=None
) -> dict:
    rules = SilenceRules()
    words = transcript.words
    start, end = max(0.0, words[first].start - 0.3), words[last].end + 0.3
    samples = decode_mono(settings.ffmpeg_bin, row["source"], start, end, 300)
    env = envelope(samples, start, rules)
    limit, floor, speech = threshold_db(env, rules)
    # On noisy sources the silence threshold falls under the room noise: judge loudness
    # against the noise floor instead, so only speech-level energy counts as speech.
    qc_limit = max(limit, floor + 6.0)
    silences = [
        s
        for s in find_silences(env, limit, rules)
        if s[0] > words[first].start and s[1] < words[last].end
    ]
    refined, changes = refine_word_clock(list(words), first, last, silences, rules)
    # Then the reverse: word edges grow over sound left outside them, so a cut never
    # clips a syllable or the start of a breath that belongs to a word.
    refined, edge_edits = extend_over_sound(refined, first, last, env, qc_limit)
    # A gap is tightened only if the audio proves it silent. ASR clocks can be late or
    # early: a local re-transcription found whole words inside gaps that the word clock
    # alone called pauses.
    pause = {
        "natural": settings.pause_natural_s,
        "tight": settings.pause_tight_s,
        "aggressive": settings.pause_aggressive_s,
    }[settings.pace]
    keep = settings.retained_pause_s / 2
    unverified = []
    filler_gaps = []
    for i in range(first, last):
        a, b = refined[i].end, refined[i + 1].start
        if b - a <= pause:
            continue
        span = (a + keep, b - keep)  # exactly what plan_timing would remove
        loud = bool(removed_energy_ok(env, [span], qc_limit))
        if verifier is None:
            if loud:
                unverified.append(i + 1)
            continue
        # With a verifier, a gap is cut only if a second transcription hears no word in
        # the span; a lone "euh" may go (a verbal tic the first ASR did not write down).
        heard = verifier.words_inside(row["source"], *span)
        spoken = [w for w in heard if re.sub(r"[^\w]", "", w.casefold()) not in FILLERS | {""}]
        if spoken:
            unverified.append(i + 1)
        elif loud:
            filler_gaps.append({"before_word": i + 1, "heard": heard})
    return {
        "threshold_db": limit,
        "qc_limit_db": qc_limit,
        "floor_db": floor,
        "speech_db": speech,
        "silences": silences,
        "refinements": [asdict(c) for c in changes],
        "refined_words": {
            str(i): [refined[i].start, refined[i].end]
            for i in range(first, last + 1)
            if (refined[i].start, refined[i].end) != (words[i].start, words[i].end)
        },
        "unverified_boundaries": unverified,
        "filler_or_breath_gaps": filler_gaps,
        "edges_grown_over_sound": edge_edits,
    }


def apply_refinement(transcript: Transcript, refinement: dict) -> Transcript:
    words = list(transcript.words)
    for key, (start, end) in refinement["refined_words"].items():
        words[int(key)] = replace(words[int(key)], start=start, end=end)
    return Transcript(
        transcript.text, words, language=transcript.language, sentences=transcript.sentences
    )


def text_of(transcript: Transcript, marks: dict[int, str], first: int, last: int) -> str:
    parts = []
    for i in range(first, last + 1):
        word = transcript.words[i].word.strip()
        mark = marks.get(i, "")
        parts.append(word if not mark or word.endswith(mark) else word + mark)
    return " ".join(parts)


def plan_clip(
    row: dict,
    manifest: list[dict],
    chat: CachedChat,
    settings: HooksLabSettings,
    chosen: list[tuple[int, int]] | None = None,
) -> dict:
    """``chosen``: word ranges already taken by replacements of the same source in this run."""
    transcript = load_transcript(row["transcript"])
    marks = punctuation_marks(transcript)
    phrases = build_phrases(transcript, marks)
    selection = row["selection"]
    first, last = selection["first_word"], selection["last_word"]
    payoff_first = min(selection["payoff_word_ids"]) if selection["payoff_word_ids"] else last
    plan: dict[str, Any] = {
        "id": row["id"],
        "original": {"first": first, "last": last, "payoff_first": payoff_first},
    }
    # Teaser boundaries are judged on the audio-refined clock (measured pauses).
    refinement = refine_clock(row, transcript, first, last, settings)
    refined = apply_refinement(transcript, refinement)
    opening, raw = plan_opening(
        chat,
        row["id"],
        refined,
        phrases,
        marks,
        clip_first=first,
        clip_last=last,
        payoff_first=payoff_first,
        min_remaining_s=settings.start_min_remaining_s,
        teaser_min_s=settings.teaser_min_s,
        teaser_max_s=settings.teaser_max_s,
        hook_threshold=settings.hook_score_threshold,
    )
    plan["opening_raw"] = raw
    replaced = None
    if opening.rule == "no_opening":
        taken = [
            (m["selection"]["first_word"], m["selection"]["last_word"])
            for m in manifest
            if m["source"] == row["source"]
        ] + list(chosen or [])
        moment, audit = alternative_moment(
            chat,
            row["id"],
            transcript,
            phrases,
            taken,
            min_s=settings.moment_min_s,
            max_s=settings.moment_max_s,
        )
        plan["replacement_audit"] = audit
        if moment is not None:
            replaced = asdict(moment)
            first, last, payoff_first = moment.first_word, moment.last_word, moment.payoff_first
            refinement = refine_clock(row, transcript, first, last, settings)
            refined = apply_refinement(transcript, refinement)
            opening, raw = plan_opening(
                chat,
                row["id"] + ":replacement",
                refined,
                phrases,
                marks,
                clip_first=first,
                clip_last=last,
                payoff_first=payoff_first,
                min_remaining_s=min(settings.start_min_remaining_s, moment.duration_s - 1),
                teaser_min_s=settings.teaser_min_s,
                teaser_max_s=settings.teaser_max_s,
                hook_threshold=settings.hook_score_threshold,
            )
            plan["replacement_opening_raw"] = raw
    start = opening.start_word
    plan["moment"] = {
        "first": start,
        "last": last,
        "payoff_first": payoff_first,
        "replaced": replaced,
        "trimmed_from": first if start != first else None,
    }
    plan["opening"] = {
        "rule": opening.rule,
        "start_reason": opening.start_reason,
        "first_sentence": opening.first_sentence,
        "first_sentence_score": opening.first_sentence_score,
        "teaser": asdict(opening.teaser) if opening.teaser else None,
        "teaser_rejections": list(opening.teaser_rejections),
        "options": [asdict(o) for o in opening.options],
    }
    context = HookContext(
        clip_id=row["id"],
        speaker=row.get("speaker", "un intervenant en interview"),
        transcript_text=text_of(transcript, marks, start, last),
        setup_text=text_of(transcript, marks, start, payoff_first - 1)
        if payoff_first > start
        else "",
        payoff_text=text_of(transcript, marks, payoff_first, last),
        first_sentence=opening.first_sentence,
        duration_s=transcript.words[last].end - transcript.words[start].start,
    )
    candidates = generate_candidates(chat, context)
    if sum(not c.violations for c in candidates) < 2:
        feedback = "; ".join(
            f"« {c.text} » : {', '.join(c.violations)}" for c in candidates if c.violations
        )
        candidates += generate_candidates(chat, context, feedback=feedback)
    winner, matches = tournament(chat, context, candidates)
    plan["hook"] = {
        "text": winner.text,
        "lines": list(layout_lines(winner.text) or ()),
        "formula": winner.formula,
        "promise": winner.promise,
        "support": winner.support,
        "candidates": [asdict(c) for c in candidates],
        "matches": [asdict(m) for m in matches],
    }
    plan["refinement"] = refinement
    return plan


def cmd_plan(args: argparse.Namespace) -> int:
    manifest = json.loads(args.manifest.read_text())
    settings = HooksLabSettings.model_validate_json(args.settings.read_text())
    args.artifacts.mkdir(parents=True, exist_ok=True)
    ledger = CostLedger(args.ledger, args.cap)
    client = OpenRouterClient(load_api_key(args.key_file), ledger)
    chat = CachedChat(client, args.model, args.artifacts / "llm-cache.json")
    plans = {}
    out = args.artifacts / "plan.json"
    if out.is_file() and not args.force:
        plans = {p["id"]: p for p in json.loads(out.read_text())}
    try:
        for row in manifest:
            if row["id"] in plans and not args.force:
                continue
            chosen = [
                (p["moment"]["first"], p["moment"]["last"])
                for p in plans.values()
                if p["moment"]["replaced"]
                and next(m for m in manifest if m["id"] == p["id"])["source"] == row["source"]
            ]
            plans[row["id"]] = plan_clip(row, manifest, chat, settings, chosen)
            out.write_text(json.dumps(list(plans.values()), ensure_ascii=False, indent=1))
            p = plans[row["id"]]
            print(
                json.dumps(
                    {
                        "id": row["id"],
                        "rule": p["opening"]["rule"],
                        "start": p["opening"]["start_reason"],
                        "teaser": bool(p["opening"]["teaser"]),
                        "replaced": bool(p["moment"]["replaced"]),
                        "hook": p["hook"]["text"],
                        "spent": round(ledger.spent(), 4),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    finally:
        client.close()
    return 0


# -- rendering --------------------------------------------------------------------------------
def _project_v1(box: FaceBox, center: float, aspect: float) -> FaceBox | None:
    crop = min(1, (9 / 16) / aspect)
    left = max(0, min(1 - crop, center - crop / 2))
    x, w = (box.x - left) / crop, box.width / crop
    if x < 0 or x + w > 1:
        return None
    return FaceBox(x, box.y, w, box.height, box.confidence)


def choose_framing(selection: WordSelection, samples, aspect: float) -> WordSelection:
    """The v1 pack rule: locked face only when one face fits the fixed crop everywhere."""
    single = [s.boxes[0] for s in samples if len(s.boxes) == 1]
    center = statistics.median(b.center[0] for b in single) if single else selection.center_x
    if (
        selection.framing == "locked_face"
        and single
        and not any(len(s.boxes) > 1 for s in samples)
        and all(_project_v1(b, center, aspect) is not None for b in single)
    ):
        return replace(selection, center_x=center)
    return replace(selection, framing="fit_blur")


def render_v1(row, transcript, selection, samples, aspect, metadata, settings, output, clip_dir):
    """Exactly the v1 pack branch of effects_lab.py, without the logo."""
    timing = plan_timing(transcript, (selection,), settings, tighten=True)
    edl = compile_lab_edit(timing, (selection,), transcript, metadata["duration_s"], settings)
    duration = edl.duration_frames / edl.fps
    windows = []
    for shot in edl.shots:
        occurrences = [o for o in shot.word_occurrences if o.word_id in selection.payoff_word_ids]
        if not occurrences or selection.framing != "locked_face":
            continue
        anchor_time = transcript.words[occurrences[0].word_id].start
        nearest = min(samples, key=lambda s: abs(s.source_time_s - anchor_time))
        if len(nearest.boxes) != 1:
            continue
        face = _project_v1(nearest.boxes[0], selection.center_x, aspect)
        if face is None:
            continue
        cx, cy = face.center
        z = settings.punch_scale
        left, top = cx * (1 - 1 / z), cy * (1 - 1 / z)
        valid = True
        for sample in samples:
            if not shot.source_in_ms / 1000 <= sample.source_time_s <= shot.source_out_ms / 1000:
                continue
            for box in sample.boxes:
                p = _project_v1(box, selection.center_x, aspect)
                if (
                    p is None
                    or p.x < left
                    or p.y < top
                    or p.x + p.width > left + 1 / z
                    or p.y + p.height > top + 1 / z
                ):
                    valid = False
        if valid:
            windows.append(
                PayoffWindow(
                    occurrences[0].timeline_in_ms / 1000,
                    occurrences[-1].timeline_out_ms / 1000,
                    face,
                )
            )
    punches = plan_punches(tuple(windows), duration, settings)
    overlays = []
    hook = make_hook_pill(
        row.get("v1_hook_text", ""),
        " ".join(w.text for w in timing.words[:8]),
        duration,
        clip_dir / "v1-hook.png",
        settings,
    )
    if hook:
        overlays.append(hook)
    result = render_lab_variant(
        source=Path(row["source"]),
        transcript=transcript,
        edl=edl,
        output=output,
        settings=settings,
        pack=True,
        punches=punches,
        overlays=tuple(overlays),
        hook_text=row.get("v1_hook_text", ""),
    )
    result["removals"] = [asdict(r) for r in timing.removals]
    return result, timing


def zoom_plan(edl, transcript, selections, samples_by_segment, aspect, settings, plan_rhythm):
    """Anchor each tight segment on the sampled faces and prove containment."""
    windows = []
    rejected = 0
    for start, end in plan_rhythm.zoomed:
        mid = (start + end) / 2
        shot = next(
            (s for s in edl.shots if s.timeline_in_ms / 1000 <= mid < s.timeline_out_ms / 1000),
            edl.shots[-1],
        )
        segment = next(
            i
            for i, sel in enumerate(selections)
            if sel.first_word <= shot.from_word_id <= sel.last_word
        )
        mode = shot.framing.mode
        offset = shot.source_in_ms / 1000 - shot.timeline_in_ms / 1000
        src_a, src_b = start + offset, end + offset
        boxes = []
        for sample in samples_by_segment[segment]:
            if src_a - 0.6 <= sample.source_time_s <= src_b + 0.6:
                for box in sample.boxes:
                    projected = project_face(asdict(box), mode, shot.framing.center_x, aspect)
                    if projected:
                        boxes.append(projected)
        scales = (
            settings.rupture_scales_face if mode == "locked_face" else settings.rupture_scales_wide
        )
        if boxes:
            ax = statistics.median(b[0] + b[2] / 2 for b in boxes)
            ay = statistics.median(b[1] + b[3] / 2 for b in boxes)
        else:
            ax, ay = 0.5, 0.42
        chosen = None
        for scale in scales:
            if boxes and all(contained(b, scale, ax, ay) for b in boxes):
                chosen = scale
                break
        if chosen is None:
            rejected += 1
            continue
        windows.append(ZoomWindow(start, end, chosen, ax, ay))
    return tuple(windows), rejected


def build_v2(
    row,
    plan,
    transcript_raw,
    metadata,
    aspect,
    settings,
    sampler,
    output,
    clip_dir,
    teaser,
    verifier=None,
):
    moment = plan["moment"]
    first_word = moment["first"]
    if teaser and plan["opening"]["teaser"]:
        first_word = min(first_word, plan["opening"]["teaser"]["first_word"])
    refinement = refine_clock(row, transcript_raw, first_word, moment["last"], settings, verifier)
    transcript = apply_refinement(transcript_raw, refinement)
    marks = punctuation_marks(transcript_raw)
    sel = row["selection"]
    body = WordSelection(
        moment["first"],
        moment["last"],
        tuple(range(moment["payoff_first"], moment["last"] + 1)),
        sel["framing"],
        sel["center_x"],
    )
    selections = [body]
    teaser_sel = None
    if teaser and plan["opening"]["teaser"]:
        t = plan["opening"]["teaser"]
        teaser_sel = WordSelection(
            t["first_word"], t["last_word"], (), sel["framing"], sel["center_x"]
        )
        selections = [teaser_sel, body]
    samples_by_segment = [
        sampler.sample_segment(
            row["source"], transcript.words[s.first_word].start, transcript.words[s.last_word].end
        )
        for s in selections
    ]
    framed = [
        choose_framing(s, samples, aspect)
        for s, samples in zip(selections, samples_by_segment, strict=True)
    ]
    # The teaser shares the body's framing decision (same speaker, same set).
    if teaser_sel is not None:
        framed[0] = replace(framed[0], framing=framed[1].framing, center_x=framed[1].center_x)
    if framed[-1].framing == "locked_face":
        settings = settings.model_copy(update={"caption_y": settings.caption_y_face})
    protect = frozenset({moment["payoff_first"], *refinement["unverified_boundaries"]})
    timing = plan_timing(
        transcript,
        tuple(framed),
        settings,
        tighten=True,
        fillers=FILLERS,
        protect_before=protect,
        ordered=teaser_sel is None,
        tighten_segments=frozenset({len(framed) - 1}),
    )
    edl = compile_lab_edit(timing, tuple(framed), transcript, metadata["duration_s"], settings)
    duration = edl.duration_frames / edl.fps
    words = caption_words_for(edl, transcript)
    cut_times = tuple(s.timeline_out_ms / 1000 for s in edl.shots[:-1])
    candidates = boundaries(words, cut_times, marks)
    teaser_cut = (edl.shots[0].timeline_out_ms / 1000,) if teaser_sel is not None else ()
    payoff_occ = [
        o.timeline_in_ms / 1000
        for shot in edl.shots[1 if teaser_sel is not None else 0 :]
        for o in shot.word_occurrences
        if o.word_id == moment["payoff_first"]
    ]
    rhythm = plan_ruptures(
        candidates,
        duration,
        first_before_s=settings.rupture_first_before_s,
        interval_min_s=settings.rupture_interval_min_s,
        interval_max_s=settings.rupture_interval_max_s,
        target_s=settings.rupture_target_s,
        forced=teaser_cut,
        start_zoomed=True,
        zoom_at=payoff_occ[0] if payoff_occ else None,
    )
    windows, rejected = zoom_plan(
        edl, transcript, framed, samples_by_segment, aspect, settings, rhythm
    )
    lines = layout_lines(plan["hook"]["text"])
    if not lines:
        raise ValueError("hook_does_not_fit_two_lines")
    hook = make_hook_title(
        lines,
        0.0,
        min(settings.hook_title_end_s, duration - 0.5),
        clip_dir / ("v2-hook-teaser.png" if teaser_sel else "v2-hook.png"),
        font_path=settings.font_path,
        size=settings.hook_title_size,
        min_size=settings.hook_title_min_size,
        y=settings.hook_title_y,
        band_opacity=settings.hook_band_opacity,
    )
    break_after = frozenset({teaser_sel.last_word}) if teaser_sel is not None else frozenset()
    result = render_v2(
        source=Path(row["source"]),
        transcript=transcript,
        edl=edl,
        output=output,
        settings=settings,
        zoom_windows=windows,
        hook=hook,
        keyword_text=plan["hook"]["text"],
        break_after=break_after,
    )
    removed = [(r.start_s, r.end_s) for r in timing.removals if r.reason == "silence"]
    rules = SilenceRules()
    start = max(0.0, transcript_raw.words[min(s.first_word for s in framed)].start - 0.3)
    end = transcript_raw.words[max(s.last_word for s in framed)].end + 0.3
    env = envelope(decode_mono(settings.ffmpeg_bin, row["source"], start, end, 300), start, rules)
    result.update(
        {
            "ruptures": {"times": rhythm.times, "kinds": rhythm.kinds},
            "zoom_rejected": rejected,
            "removals": [asdict(r) for r in timing.removals],
            "loud_removals": removed_energy_ok(env, removed, refinement["qc_limit_db"]),
            "protected_gaps": len(refinement["unverified_boundaries"]),
            "filler_or_breath_gaps": refinement["filler_or_breath_gaps"],
            "refined_boundaries": len(refinement["refinements"]),
            "teaser": teaser_sel is not None,
            "framing": [asdict(f) for f in framed],
            "samples": [[asdict(s) for s in seg] for seg in samples_by_segment],
        }
    )
    return result, timing, transcript, framed


def cmd_render(args: argparse.Namespace) -> int:
    manifest = json.loads(args.manifest.read_text())
    plans = {p["id"]: p for p in json.loads(args.plan.read_text())}
    v1_settings = EffectsSettings.model_validate_json(args.settings_v1.read_text())
    v2_settings = HooksLabSettings.model_validate_json(args.settings_v2.read_text())
    primary = LocalFaceDetector(v1_settings.detector, v1_settings)
    fallback = (
        LocalFaceDetector(v1_settings.fallback, v1_settings) if v1_settings.fallback else None
    )
    sampler = FaceSampler(primary, fallback, v1_settings)
    verifier = (
        WhisperGapVerifier(v2_settings.ffmpeg_bin, args.verify_gaps_model)
        if args.verify_gaps_model
        else None
    )
    args.output.mkdir(parents=True, exist_ok=True)
    args.artifacts.mkdir(parents=True, exist_ok=True)
    if list(args.output.glob("*.mp4")):
        raise SystemExit("output_directory_must_be_empty")
    rng = random.Random(args.seed)
    mapping = []
    report = []
    for row in manifest:
        plan = plans[row["id"]]
        transcript = load_transcript(row["transcript"])
        metadata = probe_source(Path(row["source"]), v1_settings)
        aspect = metadata["width"] / metadata["height"]
        clip_dir = args.artifacts / row["id"]
        clip_dir.mkdir(exist_ok=True)
        sel = row["selection"]
        v1_selection = WordSelection(
            sel["first_word"],
            sel["last_word"],
            tuple(sel["payoff_word_ids"]),
            sel["framing"],
            sel["center_x"],
        )
        v1_samples = sampler.sample_segment(
            row["source"],
            transcript.words[v1_selection.first_word].start,
            transcript.words[v1_selection.last_word].end,
        )
        v1_selection = choose_framing(v1_selection, v1_samples, aspect)
        names = {}
        record = {"id": row["id"], "variants": {}}
        variants = ["v1", "v2_no_teaser", "v2_teaser_rule"]
        rng.shuffle(variants)
        for variant in variants:
            name = f"{rng.getrandbits(64):016x}.mp4"
            out = args.output / name
            if variant == "v1":
                result, _timing = render_v1(
                    row,
                    transcript,
                    v1_selection,
                    v1_samples,
                    aspect,
                    metadata,
                    v1_settings,
                    out,
                    clip_dir,
                )
                words_for_qc = [asdict(w) for w in transcript.words]
                faces = measure_face_containment(
                    result["edl"],
                    [asdict(v1_selection)],
                    [[asdict(s) for s in v1_samples]],
                    aspect,
                    result["punches"],
                )
            else:
                teaser = variant == "v2_teaser_rule" and plan["opening"]["rule"] == "teaser"
                result, _timing, refined, framed = build_v2(
                    row,
                    plan,
                    transcript,
                    metadata,
                    aspect,
                    v2_settings,
                    sampler,
                    out,
                    clip_dir,
                    teaser,
                    verifier,
                )
                words_for_qc = [asdict(w) for w in refined.words]
                punches = [
                    {
                        "start_s": w["start_s"],
                        "end_s": w["end_s"],
                        "scale": w["scale"],
                        "face": {"x": w["anchor_x"], "y": w["anchor_y"], "width": 0, "height": 0},
                    }
                    for w in result["zoom_windows"]
                ]
                faces = measure_face_containment(
                    result["edl"], [asdict(f) for f in framed], result["samples"], aspect, punches
                )
            cuts = measure_word_boundaries(result["edl"], words_for_qc)
            result.update(
                {
                    "file": name,
                    "cut_inside_word_count": len(cuts["violations"]),
                    "face_outside_count": len(faces["violations"]),
                    "face_checked": faces["checked_face_boxes"],
                }
            )
            for ext in (".ass", ".filter.txt"):
                sidecar = out.with_suffix(ext)
                if sidecar.exists():
                    sidecar.replace(clip_dir / f"{variant}{ext}")
            (clip_dir / f"{variant}.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=1, default=str)
            )
            names[variant] = name
            record["variants"][variant] = {
                k: result[k]
                for k in (
                    "file",
                    "duration_s",
                    "render_seconds",
                    "cut_inside_word_count",
                    "face_outside_count",
                    "face_checked",
                )
            }
            print(
                json.dumps({"clip": row["id"], "variant": variant, **record["variants"][variant]}),
                flush=True,
            )
        mapping.append({"clip": row["id"], **names})
        report.append(record)
    rng.shuffle(mapping)
    clips = []
    for index, item in enumerate(mapping, 1):
        order = ["v1", "v2_no_teaser", "v2_teaser_rule"]
        rng.shuffle(order)
        clip_id = f"{index:02}"
        clips.append({"id": clip_id, "versions": [item[v] for v in order]})
        item.update({"clip_id": clip_id, "order": order})
    study = hashlib.sha256(json.dumps(clips, sort_keys=True).encode()).hexdigest()[:12]
    write_blind_review_v2(clips, args.output, study)
    (args.artifacts / "blind-mapping.json").write_text(
        json.dumps({"study": study, "seed": args.seed, "mapping": mapping}, indent=1)
    )
    (args.artifacts / "render-report.json").write_text(json.dumps(report, indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--settings", type=Path, required=True)
    p.add_argument("--artifacts", type=Path, required=True)
    p.add_argument("--ledger", type=Path, required=True)
    p.add_argument("--cap", type=float, required=True)
    p.add_argument("--key-file", type=Path, required=True)
    p.add_argument("--model", default="google/gemini-3.8-flash")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser("render")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--settings-v1", type=Path, required=True)
    p.add_argument("--settings-v2", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--artifacts", type=Path, required=True)
    p.add_argument("--seed", type=int, default=20261221)
    p.add_argument(
        "--verify-gaps-model",
        default="",
        help="mlx-whisper model that vetoes any pause cut where it hears a word (studio only)",
    )
    p.set_defaults(func=cmd_render)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
