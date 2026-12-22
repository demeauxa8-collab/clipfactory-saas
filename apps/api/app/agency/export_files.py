"""Archive serialization grounded in stored, compiled caption occurrences."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zipfile import ZIP_STORED, ZipFile

from ..services import storage


class ExportSizeError(ValueError):
    pass


def ascii_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:60] or "untitled"


def caption_srt(manifest: dict) -> tuple[str | None, str]:
    if not isinstance(manifest, dict) or not isinstance(manifest.get("captions", {}), dict):
        return None, "invalid_stored_caption_document"
    cues = manifest.get("captions", {}).get("cues")
    if not cues:
        return None, "stored_timed_words_unavailable"
    if not isinstance(cues, list) or any(not isinstance(cue, dict) for cue in cues):
        return None, "invalid_stored_caption_document"

    def stamp(ms):
        hours, rest = divmod(ms, 3600000)
        minutes, rest = divmod(rest, 60000)
        seconds, milliseconds = divmod(rest, 1000)
        return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"

    result = []
    previous = 0
    for cue_index, cue in enumerate(cues):
        words = cue.get("words", [])
        start, end = cue.get("timeline_in_ms"), cue.get("timeline_out_ms")
        if not isinstance(words, list) or any(not isinstance(word, dict) for word in words):
            return None, "invalid_stored_caption_document"
        if cue_index + 1 < len(cues):
            next_start = cues[cue_index + 1].get("timeline_in_ms")
            if type(end) is int and type(next_start) is int:
                end = min(end, next_start)
        if (
            type(start) is not int
            or type(end) is not int
            or start < previous
            or end <= start
            or not words
            or any(not isinstance(w.get("text"), str) for w in words)
        ):
            return None, "invalid_stored_caption_timing"
        result.append(
            f"{len(result)+1}\n{stamp(start)} --> {stamp(end)}\n"
            + " ".join(w["text"].replace("\n", " ").replace("\r", " ") for w in words)
            + "\n"
        )
        previous = end
    return "\n".join(result), "available"


def source_timestamp(url: str, seconds: float) -> str:
    parsed = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parsed.query) if k not in {"t", "start"}]
    query.append(("t", str(max(0, int(seconds)))))
    return urlunsplit(parsed._replace(query=urlencode(query)))


def _csv_safe(value) -> str:
    text = "" if value is None else str(value)
    # Spreadsheet readers must treat user-written titles as text, never formulas.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def build_archive(rows: list[dict], folder: Path, max_bytes: int, metadata_max_bytes: int) -> Path:
    archive = folder / "clips.zip"
    output = io.StringIO(newline="")
    columns = [
        "clip_id",
        "file",
        "title",
        "hook",
        "subtitle_text",
        "transcript_excerpt",
        "duration_seconds",
        "score",
        "score_reason",
        "workflow_status",
        "compliance",
        "compliance_notes",
        "publication_text",
        "source_url",
        "srt_status",
    ]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    total = 0
    with ZipFile(archive, "w", compression=ZIP_STORED) as zipped:
        for number, row in enumerate(rows, 1):
            name = "_".join(
                (
                    ascii_name(row.get("client_name") or "client"),
                    ascii_name(row["campaign_name"]),
                    f"{number:02}",
                    ascii_name(row["title"] or "clip"),
                )
            )
            path = folder / f"{number}.mp4"
            try:
                total += storage.download_file(row["r2_key"], str(path), max_bytes - total)
            except ValueError as exc:
                raise ExportSizeError("Export exceeds the configured size limit") from exc
            zipped.write(path, name + ".mp4")
            path.unlink()
            manifest_path = folder / "manifest.json"
            manifest = {}
            try:
                storage.download_file(
                    row["r2_key"].removesuffix(".mp4") + ".manifest.json",
                    str(manifest_path),
                    metadata_max_bytes,
                )
            except FileNotFoundError:
                srt, reason = None, "stored_timed_words_unavailable"
            else:
                try:
                    manifest = json.loads(manifest_path.read_text())
                except (ValueError, UnicodeError):
                    srt, reason = None, "invalid_stored_caption_document"
                else:
                    srt, reason = caption_srt(manifest)
            if srt:
                zipped.writestr(name + ".srt", srt)
            compliance = row["compliance"]
            if compliance["publication_text"]:
                zipped.writestr(name + ".txt", compliance["publication_text"].encode("utf-8-sig"))
            entry = {
                "clip_id": row["id"],
                "file": name + ".mp4",
                "title": row["title"],
                "hook": row["hook_text"],
                "subtitle_text": (
                    " ".join(
                        word["text"]
                        for cue in manifest["captions"]["cues"]
                        for word in cue["words"]
                    )
                    if srt
                    else ""
                ),
                "transcript_excerpt": row["transcript_excerpt"],
                "duration_seconds": row["rendered_duration_seconds"] or row["duration_seconds"],
                "score": row["score_total"],
                "score_reason": row["rationale"],
                "workflow_status": row["workflow_status"],
                "compliance": compliance["status"],
                "compliance_notes": " ".join(
                    rule["reason"]
                    for rule in compliance["rules"].values()
                    if rule["status"] != "compliant"
                ),
                "publication_text": compliance["publication_text"],
                "source_url": source_timestamp(row["source_url"], row["start_seconds"]),
                "srt_status": reason,
            }
            writer.writerow({key: _csv_safe(value) for key, value in entry.items()})
            if zipped.fp.tell() + len(output.getvalue().encode()) > max_bytes:
                raise ExportSizeError("Export exceeds the configured size limit")
        zipped.writestr("clips.csv", output.getvalue().encode("utf-8-sig"))
    if archive.stat().st_size > max_bytes:
        raise ExportSizeError("Export exceeds the configured size limit")
    return archive
