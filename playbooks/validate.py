#!/usr/bin/env python3
"""Validate the editorial playbooks and their catalogues.

Usage (from the repository root):
    uv run --with jsonschema --with pyyaml python playbooks/validate.py
    uv run --with jsonschema --with pyyaml python playbooks/validate.py --no-code playbooks/podcast_interview.yaml

Checks, in order:
1. YAML parses, with no duplicate keys.
2. JSON Schema (schema.json), strict: no unknown key anywhere.
3. Catalogues: references (urls, verbatim quotes), library stats, base brief, reasons.
4. Playbook semantics JSON Schema cannot express: weights sum to 1, durations inside the
   pipeline bounds, refused effects banned, evidence levels backed by the right kind of
   source, brief fields read by something, readiness coherent with what is missing, edit
   support recomputed from what the production runner can do, FR/EN parity.
5. Code coherence (skipped with --no-code or outside the repository): caption themes, EDL
   vocabulary, render adapter (framing, transitions, caption themes, effects, hook title),
   source resolution, judge default, 12-60 s bounds, roll caps, campaign columns and limits,
   golden rejection reasons are re-read from the code and compared with CODE_SNAPSHOT.
6. Privacy lint (the repository is public) on every playbook file and on
   docs/playbooks.md and docs/second-brain.md: no local path, e-mail, library clip id,
   UUID or TikTok post id, and none of the private tokens listed in the file named by the
   CLIPFACTORY_PRIVATE_DENYLIST environment variable (kept outside the repository).
Exit code 1 on any error.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCHEMA_PATH = HERE / "schema.json"
CATALOG_FILES = {
    "references.yaml": "references_catalog",
    "library-stats.yaml": "library_stats_catalog",
    "brief-base.yaml": "brief_base_catalog",
    "reasons.yaml": "reasons_catalog",
}
DOC_FILES = ("docs/playbooks.md", "docs/second-brain.md")
DENYLIST_ENV = "CLIPFACTORY_PRIVATE_DENYLIST"

# Effects the editing audit refuses for talking content. Every playbook must ban all of them.
REFUSED_EFFECTS = frozenset(
    {"flash", "shake", "blur", "color_pop", "hard_impact", "speed_ramp", "glitch", "rgb_split", "ken_burns", "grain"}
)
# Punch-in guard rails from the editing audit (V1-2): at most one every 6 s, never in the first
# 1.5 s or the last 1.0 s, scale at most 1.15 (the audit's ceiling before visible softening).
PUNCH_IN_MIN_GAP_S = 6.0
EFFECT_MIN_FIRST_S = 1.5
EFFECT_MIN_LAST_S = 1.0
EFFECT_MAX_SCALE = 1.15

# What the production code does today. validate.py --code (default) re-reads these facts from the
# worker, the API and the migrations; a mismatch means the code moved and the playbooks' "support"
# blocks must be re-assessed.
CODE_SNAPSHOT: dict[str, Any] = {
    "caption_themes": ["hook_bold", "none", "proof_clean", "reaction_pop", "standard_karaoke"],
    "theme_max_words": {"hook_bold": 2, "proof_clean": 3, "reaction_pop": 2, "standard_karaoke": 3},
    "edl_framing_modes": ["fit_blur", "follow_primary_face", "locked_face", "pip_proof", "screen_focus", "source_safe"],
    "edl_effects": ["blur", "color_pop", "flash", "freeze", "punch_in", "shake", "speed_ramp", "zoom_out"],
    "edl_transitions": ["contrast", "hard_cut", "hard_impact", "reveal", "time_jump", "white_dip"],
    "default_caption_theme": "standard_karaoke",
    "runner_framing_modes": ["face_crop", "fit_blur"],
    # The runner picks white_dip at a scene-change joint between segments, hard_cut otherwise.
    "runner_transitions": ["hard_cut", "white_dip"],
    # "none" only on shots whose source already carries burned-in captions; never a campaign choice.
    "runner_caption_themes": ["none", "standard_karaoke"],
    "runner_passes_effects": False,
    "runner_passes_hook_text": False,
    "source_max_height": 1080,
    "judge_enabled_by_default": False,
    "min_clip_seconds": 12.0,
    "max_clip_seconds": 60.0,
    "max_pre_roll_ms": 250,
    "max_post_roll_ms": 400,
    "campaign_columns": {
        "name": 80, "audience": 400, "niche": 120, "tone": 120, "goal": 400,
        "avoid_topics": None, "example_hooks": None,
    },
    "api_max_length": {"name": 80, "audience": 400, "niche": 120, "tone": 120, "goal": 400},
    "sanitizer_lists": {"avoid_topics": [20, 80], "example_hooks": [10, 160]},
    "golden_reasons": [
        "accroche_faible", "audio", "autre", "cadrage", "chute_absente", "fin_coupee", "hors_brief",
        "ouverture_sans_contexte", "promesse_non_tenue", "sous_titres", "trop_court", "trop_long",
    ],
}
# Playbook layout id -> EDL framing mode (None: no renderer support at all).
LAYOUT_TO_EDL = {
    "locked_face": "locked_face", "fit_blur": "fit_blur", "screen_focus": "screen_focus",
    "source_safe": "source_safe", "follow_active_speaker": None, "split_stack_two": None,
    "facecam_over_game": None,
}
RUNNER_TO_EDL = {"face_crop": "locked_face", "fit_blur": "fit_blur"}
SUPPORT_ORDER = {"supported": 0, "partial": 1, "planned": 2}

CITED_KINDS = frozenset({"web_official", "web_platform", "academic", "internal_audit", "internal_code", "internal_report"})
QUOTE_KINDS = frozenset({"web_official", "web_platform", "web_third_party", "press", "academic", "founder_craft_ref"})
URL_KINDS = QUOTE_KINDS | {"internal_code"}

_PATH_RE = re.compile(r"(/Users/|/home/[a-z]|/private/(tmp|var)|(?<![\w.])~/|[A-Za-z]:\\|\.sqlite\b|\.jsonl\b)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}(?![\w-])")
_CLIP_ID_RE = re.compile(r"\bcf_[0-9a-f]{16}\b")
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_TIKTOK_ID_RE = re.compile(r"\b\d{19}\b")


# ---------------------------------------------------------------- loading
class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping(loader: UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return yaml.load(fh, Loader=UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass


def schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _sub_validator(defname: str) -> Draft202012Validator:
    s = schema()
    return Draft202012Validator({"$ref": f"#/$defs/{defname}", "$defs": s["$defs"]})


def _schema_errors(validator: Draft202012Validator, data: Any) -> list[str]:
    out = []
    for err in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]):
        loc = "/".join(str(p) for p in err.absolute_path) or "<root>"
        out.append(f"schema: {loc}: {err.message[:240]}")
    return out


def playbook_files(root: Path = HERE) -> list[Path]:
    return sorted(p for p in root.glob("*.yaml") if p.name not in CATALOG_FILES)


# ---------------------------------------------------------------- helpers
def _walk(node: Any, path: str = ""):
    yield path, node
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}/{i}")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u00a0", " ")):
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).lower()


# ---------------------------------------------------------------- privacy
def load_denylist(env: dict[str, str] | None = None) -> list[str] | None:
    """Private tokens from the file named by CLIPFACTORY_PRIVATE_DENYLIST, or None if unset.

    The file lives outside the repository (one token per line, '#' comments). It is never
    hashed into the repository: a hash of a name or a video id can be confirmed by anyone
    who guesses the name, so publishing hashes leaks membership."""
    env = os.environ if env is None else env
    path = env.get(DENYLIST_ENV)
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"{DENYLIST_ENV} points to a missing file")
    tokens = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            tokens.append(line)
    return tokens


def privacy_errors(text: str, denylist: list[str] | None) -> list[str]:
    errs: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if _PATH_RE.search(line):
            errs.append(f"privacy: line {lineno}: looks like a local path or a private file")
        if _EMAIL_RE.search(line):
            errs.append(f"privacy: line {lineno}: e-mail address")
        if _CLIP_ID_RE.search(line):
            errs.append(f"privacy: line {lineno}: library clip id")
        if _UUID_RE.search(line):
            errs.append(f"privacy: line {lineno}: UUID (job, campaign or user id?)")
        if _TIKTOK_ID_RE.search(line):
            errs.append(f"privacy: line {lineno}: 19-digit post id")
    if denylist:
        normalized = _norm(text)
        lines = [_norm(line) for line in text.splitlines()]
        for idx, token in enumerate(denylist, 1):
            tok = _norm(token)
            if not tok:
                continue
            if len(tok) < 5:
                pattern = re.compile(rf"(?<![\w]){re.escape(tok)}(?![\w])")
                hit = pattern.search(normalized)
            else:
                hit = tok in normalized
            if hit:
                where = next((i for i, ln in enumerate(lines, 1) if tok in ln), "?")
                # Never print the token itself: CI logs are public too.
                errs.append(f"privacy: line {where}: matches private deny-list entry #{idx}")
    return errs


# ---------------------------------------------------------------- code facts
def _literal_assign(tree: ast.AST, name: str) -> ast.AST | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            return node.value
    return None


def _frozenset_literal(node: ast.AST | None) -> list[str]:
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "frozenset" and node.args:
        node = node.args[0]
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        return sorted(ast.literal_eval(elt) for elt in node.elts)
    raise ValueError("not a set literal")


def _string_constants(node: ast.AST) -> list[str]:
    """Every string literal inside an expression (handles conditional expressions)."""
    return sorted({n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)})


def _number(tree: ast.AST, name: str) -> float:
    value = _literal_assign(tree, name)
    if value is None:
        raise ValueError(f"{name} not found")
    return float(ast.literal_eval(value))


def code_facts(repo: Path = REPO) -> dict[str, Any]:
    """Re-read from the code every fact listed in CODE_SNAPSHOT."""
    worker = repo / "apps/worker/app"
    pipe = worker / "pipeline"
    facts: dict[str, Any] = {}

    caps = ast.parse((pipe / "edl_captions.py").read_text(encoding="utf-8"))
    facts["caption_themes"] = _frozenset_literal(_literal_assign(caps, "_THEMES"))
    styles = _literal_assign(caps, "THEME_STYLES")
    max_words = {}
    for key, call in zip(styles.keys, styles.values):  # type: ignore[union-attr]
        args = [ast.literal_eval(a) for a in call.args]
        max_words[ast.literal_eval(key)] = args[6]
    facts["theme_max_words"] = dict(sorted(max_words.items()))

    edl = ast.parse((pipe / "edl.py").read_text(encoding="utf-8"))
    facts["edl_framing_modes"] = _frozenset_literal(_literal_assign(edl, "SUPPORTED_FRAMING_MODES"))
    facts["edl_effects"] = _frozenset_literal(_literal_assign(edl, "SUPPORTED_EFFECTS"))
    facts["edl_transitions"] = _frozenset_literal(_literal_assign(edl, "SUPPORTED_TRANSITIONS"))
    facts["max_pre_roll_ms"] = int(_number(edl, "MAX_PRE_ROLL_MS"))
    facts["max_post_roll_ms"] = int(_number(edl, "MAX_POST_ROLL_MS"))
    default_theme = None
    for node in ast.walk(edl):
        if isinstance(node, ast.ClassDef) and node.name == "EditShotIntent":
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and getattr(stmt.target, "id", "") == "caption_theme":
                    default_theme = ast.literal_eval(stmt.value)
    facts["default_caption_theme"] = default_theme

    render = ast.parse((pipe / "clip_render.py").read_text(encoding="utf-8"))
    runner_modes: list[str] | None = None
    transitions: set[str] = set()
    themes: set[str] = set()
    passes_effects = False
    passes_hook_text = False
    for node in ast.walk(render):
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.NotIn) and getattr(node.left, "id", "") == "mode":
            runner_modes = _frozenset_literal(node.comparators[0])
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "EditShotIntent":
            for kw in node.keywords:
                if kw.arg == "transition_out":
                    transitions.update(_string_constants(kw.value))
                if kw.arg == "caption_theme":
                    themes.update(_string_constants(kw.value))
                if kw.arg == "effects":
                    passes_effects = True
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "write_ass_for_edl":
            passes_hook_text = passes_hook_text or any(kw.arg == "hook_text" for kw in node.keywords)
    facts["runner_framing_modes"] = runner_modes
    facts["runner_transitions"] = sorted(transitions)
    facts["runner_caption_themes"] = sorted(themes) or [default_theme]
    facts["runner_passes_effects"] = passes_effects
    facts["runner_passes_hook_text"] = passes_hook_text

    settings = ast.parse((worker / "settings.py").read_text(encoding="utf-8"))
    for node in ast.walk(settings):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "source_max_height" and isinstance(node.value, ast.Call):
                facts["source_max_height"] = next(ast.literal_eval(k.value) for k in node.value.keywords if k.arg == "default")
            if node.target.id == "clip_judge_enabled":
                facts["judge_enabled_by_default"] = ast.literal_eval(node.value)

    bounds = ast.parse((pipe / "boundaries.py").read_text(encoding="utf-8"))
    facts["min_clip_seconds"] = _number(bounds, "MIN_CLIP_SECONDS")
    facts["max_clip_seconds"] = _number(bounds, "MAX_CLIP_SECONDS")

    sql = (repo / "db/migrations/0002_campaigns_costs_vision.sql").read_text(encoding="utf-8")
    block = re.search(r"create table public\.campaigns \((.*?)\n\);", sql, re.S)
    if not block:
        raise ValueError("campaigns table not found")
    columns: dict[str, int | None] = {}
    for line in block.group(1).splitlines():
        m = re.match(r"\s*([a-z_]+)\s+(text\[\]|text)\b", line)
        if not m or m.group(1) in {"id", "user_id"}:
            continue
        limit = re.search(r"char_length\(\w+\)\s*(?:<=\s*(\d+)|between\s+\d+\s+and\s+(\d+))", line)
        columns[m.group(1)] = int(limit.group(1) or limit.group(2)) if limit else None
    facts["campaign_columns"] = columns

    api = ast.parse((repo / "apps/api/app/schemas.py").read_text(encoding="utf-8"))
    api_limits: dict[str, int] = {}
    for node in ast.walk(api):
        if isinstance(node, ast.ClassDef) and node.name == "CampaignCreate":
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.value, ast.Call):
                    for kw in stmt.value.keywords:
                        if kw.arg == "max_length":
                            api_limits[stmt.target.id] = ast.literal_eval(kw.value)  # type: ignore[union-attr]
    facts["api_max_length"] = api_limits

    safety = ast.parse((worker / "safety.py").read_text(encoding="utf-8"))
    lists: dict[str, list[int]] = {}
    for node in ast.walk(safety):
        if isinstance(node, ast.FunctionDef) and node.name == "sanitize_campaign":
            ret = next(n for n in ast.walk(node) if isinstance(n, ast.Return))
            for key, call in zip(ret.value.keys, ret.value.values):  # type: ignore[union-attr]
                if getattr(call.func, "id", "") == "sanitize_list":
                    kws = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}
                    lists[ast.literal_eval(key)] = [kws["max_items"], kws["max_len_each"]]
    facts["sanitizer_lists"] = lists

    judge = ast.parse((worker / "golden/judge.py").read_text(encoding="utf-8"))
    reasons = _literal_assign(judge, "REASONS")
    facts["golden_reasons"] = sorted(ast.literal_eval(k) for k in reasons.keys)  # type: ignore[union-attr]
    return facts


def code_errors(repo: Path = REPO) -> list[str]:
    try:
        facts = code_facts(repo)
    except (OSError, ValueError, SyntaxError, StopIteration, AttributeError, KeyError, IndexError) as exc:
        return [f"code: could not read the code facts ({type(exc).__name__}: {exc})"]
    errs = []
    for key, expected in CODE_SNAPSHOT.items():
        got = facts.get(key)
        if got != expected:
            errs.append(f"code: {key} changed in the code: snapshot {expected!r}, code {got!r} -> re-assess playbook support")
    return errs


def in_repository(repo: Path = REPO) -> bool:
    return (repo / "apps/worker/app/pipeline/edl.py").is_file()


# ---------------------------------------------------------------- catalogues
def validate_references(data: Any) -> tuple[list[str], dict[str, dict]]:
    errs = _schema_errors(_sub_validator("references_catalog"), data)
    refs: dict[str, dict] = {}
    if errs:
        return errs, refs
    for ref in data["references"]:
        rid = ref["id"]
        if rid in refs:
            errs.append(f"references: duplicate id {rid}")
        refs[rid] = ref
        if ref["kind"] in URL_KINDS and "url" not in ref:
            errs.append(f"references: {rid}: a {ref['kind']} source needs a url")
        if ref["kind"] in QUOTE_KINDS and ref["reliability"] != "NV" and "quote" not in ref:
            errs.append(f"references: {rid}: a read web/craft/academic source needs a verbatim quote (or reliability NV)")
        if ref["kind"] == "web_third_party" and ref["reliability"] == "V":
            errs.append(f"references: {rid}: a vendor page cannot be V; use T")
    return errs, refs


def validate_library_stats(data: Any) -> tuple[list[str], dict[str, dict]]:
    errs = _schema_errors(_sub_validator("library_stats_catalog"), data)
    stats: dict[str, dict] = {}
    if errs:
        return errs, stats
    for st in data["stats"]:
        if st["id"] in stats:
            errs.append(f"library-stats: duplicate id {st['id']}")
        stats[st["id"]] = st
    snap = data["snapshot"]
    if snap["runs_with_main_clips"] > snap["runs"]:
        errs.append("library-stats: more runs with main clips than runs")
    annot = snap["annotator"].lower()
    if snap["human_ratings"] == 0 and "human" in annot and "no stored human" not in annot:
        errs.append("library-stats: annotator mentions human labels while human_ratings is 0")
    return errs, stats


def _field_rule_errors(field: dict, where: str) -> list[str]:
    errs = []
    kind = field["kind"]
    has = set(field)
    if kind == "text" and "max_chars" not in has:
        errs.append(f"{where}: text field needs max_chars")
    if kind == "list":
        if not {"max_items", "list_of"} <= has:
            errs.append(f"{where}: list field needs max_items and list_of")
        elif field["list_of"] == "text" and "max_chars" not in has:
            errs.append(f"{where}: list of text needs max_chars")
        elif field["list_of"] == "enum" and "options" not in has:
            errs.append(f"{where}: list of enum needs options")
    if kind == "enum" and "options" not in has:
        errs.append(f"{where}: enum field needs options")
    if "options" in has and not (kind == "enum" or (kind == "list" and field.get("list_of") == "enum")):
        errs.append(f"{where}: options only make sense for enums")
    if kind == "number":
        if not {"min", "max"} <= has:
            errs.append(f"{where}: number field needs min and max")
        elif field["min"] > field["max"]:
            errs.append(f"{where}: min above max")
    if kind != "list" and "list_of" in has:
        errs.append(f"{where}: list_of only for lists")
    if "default" in field:
        errs += _default_errors(field, field["default"], where)
    return errs


def _default_errors(field: dict, default: Any, where: str) -> list[str]:
    kind = field["kind"]
    ok = {
        "text": isinstance(default, str),
        "enum": isinstance(default, str) and default in field.get("options", []),
        "boolean": isinstance(default, bool),
        "number": isinstance(default, (int, float)) and not isinstance(default, bool)
        and field.get("min", default) <= default <= field.get("max", default),
        "list": isinstance(default, list),
    }[kind]
    return [] if ok else [f"{where}: default {default!r} is not valid for this field"]


def validate_brief_base(data: Any) -> tuple[list[str], dict[str, dict]]:
    errs = _schema_errors(_sub_validator("brief_base_catalog"), data)
    fields: dict[str, dict] = {}
    if errs:
        return errs, fields
    for f in data["fields"]:
        where = f"brief-base: {f['key']}"
        if f["key"] in fields:
            errs.append(f"{where}: duplicate key")
        fields[f["key"]] = f
        errs += _field_rule_errors(f, where)
        if f["stored_today"]:
            if f.get("column") != f"campaigns.{f['key']}":
                errs.append(f"{where}: stored field must name its column campaigns.{f['key']}")
            if "consumed_today" not in f:
                errs.append(f"{where}: stored field must say what reads it today (consumed_today)")
        else:
            if "column" in f or f.get("consumed_today"):
                errs.append(f"{where}: a proposed field has no column and no reader today")
    expected_stored = set(CODE_SNAPSHOT["campaign_columns"])
    stored = {k for k, f in fields.items() if f["stored_today"]}
    if stored != expected_stored:
        errs.append(f"brief-base: stored fields {sorted(stored)} differ from the campaigns columns {sorted(expected_stored)}")
    for key, limit in CODE_SNAPSHOT["campaign_columns"].items():
        f = fields.get(key)
        if f and limit is not None and f.get("max_chars") != limit:
            errs.append(f"brief-base: {key}.max_chars must equal the column limit {limit}")
    for key, (items, chars) in CODE_SNAPSHOT["sanitizer_lists"].items():
        f = fields.get(key)
        if f and (f.get("max_items"), f.get("max_chars")) != (items, chars):
            errs.append(f"brief-base: {key} limits must equal the prompt sanitizer ({items} x {chars})")
    pid = fields.get("playbook_id")
    if not pid or not pid["required"]:
        errs.append("brief-base: playbook_id must exist and be required")
    return errs, fields


def validate_reasons(data: Any) -> tuple[list[str], dict[str, dict]]:
    errs = _schema_errors(_sub_validator("reasons_catalog"), data)
    reasons: dict[str, dict] = {}
    if errs:
        return errs, reasons
    for r in data["reasons"]:
        if r["code"] in reasons:
            errs.append(f"reasons: duplicate code {r['code']}")
        reasons[r["code"]] = r
    b0 = sorted(c for c, r in reasons.items() if r["origin"] == "b0_golden")
    if b0 != CODE_SNAPSHOT["golden_reasons"]:
        errs.append(f"reasons: b0_golden codes {b0} differ from the golden judge {CODE_SNAPSHOT['golden_reasons']}")
    return errs, reasons


# ---------------------------------------------------------------- edit support (what the runner can do today)
def computed_support(preset: dict) -> dict[str, str]:
    snap = CODE_SNAPSHOT
    runner_layouts = {RUNNER_TO_EDL[m] for m in snap["runner_framing_modes"]}
    layout = preset["layout"]["default"]
    edl_mode = LAYOUT_TO_EDL[layout]
    if edl_mode in runner_layouts:
        layout_s = "supported"
    elif edl_mode in snap["edl_framing_modes"] and edl_mode != "pip_proof":
        layout_s = "partial"
    else:
        layout_s = "planned"

    theme = preset["captions"]["theme"]
    if theme == snap["default_caption_theme"] and theme in snap["runner_caption_themes"]:
        caps_s = "supported"
    elif theme in snap["caption_themes"]:
        # The renderer knows it; the runner emits it only in its own case ("none" on burned-in
        # source captions) or never: a campaign cannot choose it yet.
        caps_s = "partial"
    else:
        caps_s = "planned"
    if preset["captions"]["emphasis_keyword"]:
        caps_s = "planned"  # no second highlight colour exists in the caption renderer

    hook_s = "supported"
    if preset["hook_title"]["enabled"]:
        hook_s = "supported" if snap["runner_passes_hook_text"] else "planned"

    pace_s = "supported" if preset["pace"] == "natural" else "planned"  # no silence tightening exists

    allowed = [e["id"] for e in preset["effects"]["allowed"]]
    if not allowed:
        eff_s = "supported"
    elif snap["runner_passes_effects"]:
        eff_s = "supported"
    else:
        eff_s = "partial" if all(a in snap["edl_effects"] for a in allowed) else "planned"

    tr = set(preset["transitions"]["allowed"])
    if tr <= set(snap["runner_transitions"]):
        tr_s = "supported"
    else:
        tr_s = "partial" if tr <= set(snap["edl_transitions"]) else "planned"

    au = preset["audio"]
    audio_s = "supported" if au["music"] == "off" and au["sfx"] == "off" else "planned"
    return {"layout": layout_s, "captions": caps_s, "hook_title": hook_s, "pace": pace_s,
            "effects": eff_s, "transitions": tr_s, "audio": audio_s}


# ---------------------------------------------------------------- playbook semantics
def _evidence_nodes(pb: dict):
    for path, node in _walk(pb):
        if isinstance(node, dict) and set(node) >= {"level", "sources"} and path.endswith("evidence"):
            yield path, node


def semantic_errors(pb: dict, ctx: dict[str, dict], filename_id: str | None) -> list[str]:
    refs, stats, base, reasons = ctx["refs"], ctx["stats"], ctx["base"], ctx["reasons"]
    errs: list[str] = []
    if filename_id is not None and pb["id"] != filename_id:
        errs.append(f"semantic: id {pb['id']!r} does not match the file name {filename_id!r}")
    if pb["status"] == "reviewed" and int(pb["playbook_version"].split(".")[0]) < 1:
        errs.append("semantic: a reviewed playbook starts at version 1.0.0")

    # routing
    for n in pb["routing"]["neighbours"]:
        if n["type"] == pb["id"]:
            errs.append("semantic: routing neighbour cannot be the playbook itself")

    # signals
    sig_ids = [s["id"] for s in pb["signals"]]
    if len(set(sig_ids)) != len(sig_ids):
        errs.append("semantic: duplicate signal id")
    if "speech" not in sig_ids:
        errs.append("semantic: every playbook must say how 'speech' is used (the pipeline is transcript-driven)")

    # brief
    brief = pb["brief"]
    over_keys = [o["key"] for o in brief["base_overrides"]]
    if len(set(over_keys)) != len(over_keys):
        errs.append("semantic: duplicate brief override")
    for o in brief["base_overrides"]:
        b = base.get(o["key"])
        if b is None:
            errs.append(f"semantic: brief override {o['key']!r} is not a base field")
            continue
        if b["required"] and not o["required"]:
            errs.append(f"semantic: brief override cannot make required base field {o['key']!r} optional")
        if "default" in o:
            errs += _default_errors(b, o["default"], f"semantic: brief override {o['key']}")
    type_keys = [f["key"] for f in brief["fields"]]
    if len(set(type_keys)) != len(type_keys):
        errs.append("semantic: duplicate brief field key")
    for f in brief["fields"]:
        if f["key"] in base:
            errs.append(f"semantic: brief field {f['key']!r} duplicates a base field; use base_overrides")
        errs += _field_rule_errors(f, f"semantic: brief field {f['key']}")
    specific_required = sum(o["required"] for o in brief["base_overrides"]) + sum(f["required"] for f in brief["fields"])
    if specific_required < 2:
        errs.append("semantic: a type brief must require at least two type-specific or overridden fields")

    # selection
    total = sum(c["weight"] for c in pb["selection"]["criteria"])
    if abs(total - 1.0) > 0.001:
        errs.append(f"semantic: selection weights sum to {total:.3f}, expected 1.0")
    for key in ("criteria", "exclusions"):
        ids = [c["id"] for c in pb["selection"][key]]
        if len(set(ids)) != len(ids):
            errs.append(f"semantic: duplicate selection {key} id")
    if not any(e["severity"] == "reject" for e in pb["selection"]["exclusions"]):
        errs.append("semantic: at least one exclusion must be a hard 'reject'")
    if pb["selection"]["weights_status"] == "calibrated" and pb["status"] != "reviewed":
        errs.append("semantic: calibrated weights require status 'reviewed'")

    # reason codes
    for path, node in _walk(pb):
        if isinstance(node, dict) and "reason_code" in node and node["reason_code"] not in reasons:
            errs.append(f"semantic: {path}: unknown reason_code {node['reason_code']!r}")

    # durations
    d = pb["durations"]
    floor, cap = CODE_SNAPSHOT["min_clip_seconds"], CODE_SNAPSHOT["max_clip_seconds"]
    if not floor <= d["min_s"] <= d["ideal_s"] <= d["max_s"] <= cap:
        errs.append(f"semantic: durations must satisfy {floor:g} <= min <= ideal <= max <= {cap:g} (pipeline bounds)")
    if "wanted_max_s" in d and d["wanted_max_s"] <= cap:
        errs.append("semantic: wanted_max_s is only for lengths above the pipeline cap")

    # structures
    st_ids = [s["id"] for s in pb["structures"]]
    if len(set(st_ids)) != len(st_ids):
        errs.append("semantic: duplicate structure id")
    if not any(s["fit"] == "primary" for s in pb["structures"]):
        errs.append("semantic: at least one primary structure")

    # hooks
    ids = [h["id"] for h in pb["hooks"]["formulas"]]
    if len(set(ids)) != len(ids):
        errs.append("semantic: duplicate hook formula id")
    for h in pb["hooks"]["formulas"]:
        if len(h["examples"]["fr"]) < 2:
            errs.append(f"semantic: hook formula {h['id']} needs at least two examples per language")
        for lang in ("fr", "en"):
            for ex in h["examples"][lang]:
                if "%" in ex:
                    errs.append(f"semantic: hook formula {h['id']}: an example contains a percentage; never model an invented statistic")
    for key in ("opening_rules", "ending_rules"):
        rids = [r["id"] for r in pb["hooks"][key]]
        if len(set(rids)) != len(rids):
            errs.append(f"semantic: duplicate {key} id")
    if not any(r.get("window_s", 99) <= 3 for r in pb["hooks"]["opening_rules"]):
        errs.append("semantic: opening_rules must include a rule scoped to the first 3 seconds")

    # edit preset
    ep = pb["edit_preset"]
    lay = ep["layout"]
    if lay["default"] in lay["alternatives"]:
        errs.append("semantic: layout default repeated in alternatives")
    if ep["captions"]["theme"] not in CODE_SNAPSHOT["caption_themes"]:
        errs.append("semantic: caption theme unknown to the renderer")
    ht = ep["hook_title"]
    if ht["show_until_s"] <= ht["show_from_s"]:
        errs.append("semantic: hook_title.show_until_s must exceed show_from_s")
    if ht["enabled"] and not ht["must_differ_from_first_sentence"]:
        errs.append("semantic: an enabled hook title must not repeat the first spoken sentence")
    eff = ep["effects"]
    banned = {b.lower() for b in eff["banned"]}
    missing = REFUSED_EFFECTS - banned
    if missing:
        errs.append(f"semantic: effects.banned must list every refused effect; missing {sorted(missing)}")
    allowed_ids = [a["id"] for a in eff["allowed"]]
    if len(set(allowed_ids)) != len(allowed_ids):
        errs.append("semantic: duplicate allowed effect")
    for a in eff["allowed"]:
        if a["id"] in banned:
            errs.append(f"semantic: effect {a['id']} is both allowed and banned")
        if a["id"] not in CODE_SNAPSHOT["edl_effects"]:
            errs.append(f"semantic: effect {a['id']} is unknown to the renderer")
        if a["min_gap_s"] < PUNCH_IN_MIN_GAP_S:
            errs.append(f"semantic: effect {a['id']}: min_gap_s below {PUNCH_IN_MIN_GAP_S:g} (editing audit)")
        if a["forbidden_in_first_s"] < EFFECT_MIN_FIRST_S or a["forbidden_in_last_s"] < EFFECT_MIN_LAST_S:
            errs.append(f"semantic: effect {a['id']}: must stay out of the first {EFFECT_MIN_FIRST_S:g} s and last {EFFECT_MIN_LAST_S:g} s")
        if a["scale"] > EFFECT_MAX_SCALE:
            errs.append(f"semantic: effect {a['id']}: scale above {EFFECT_MAX_SCALE} (editing audit ceiling)")
    tr = ep["transitions"]
    if tr["default"] not in tr["allowed"]:
        errs.append("semantic: default transition not in allowed transitions")
    expected = computed_support(ep)
    for block, level in expected.items():
        if ep["support"][block] != level:
            errs.append(f"semantic: edit_preset.support.{block} is {ep['support'][block]!r} but the runner gives {level!r}")

    # judge
    checks = pb["judge"]["checks"]
    cids = [c["id"] for c in checks]
    if len(set(cids)) != len(cids):
        errs.append("semantic: duplicate judge check id")
    if not any(c["severity"] == "fatal" for c in checks):
        errs.append("semantic: judge needs at least one fatal check")
    if not any(c["reason_code"] == "fin_coupee" for c in checks):
        errs.append("semantic: judge must check the ending (fin_coupee), the dominant measured failure")

    # FR/EN parity
    for path, node in _walk(pb):
        if isinstance(node, dict) and set(node) == {"fr", "en"}:
            if isinstance(node["fr"], list) and len(node["fr"]) != len(node["en"]):
                errs.append(f"semantic: {path}: fr/en lists differ in length")
            if isinstance(node["fr"], str) and node["fr"].strip() == node["en"].strip() and len(node["fr"]) > 25:
                errs.append(f"semantic: {path}: fr and en are identical (untranslated?)")

    # evidence
    for path, ev in _evidence_nodes(pb):
        srcs = ev["sources"]
        for s in srcs:
            if s not in refs and s not in stats:
                errs.append(f"semantic: {path}: unknown source {s!r}")
        known_refs = [refs[s] for s in srcs if s in refs]
        if ev["level"] == "measured" and not any(s in stats for s in srcs):
            errs.append(f"semantic: {path}: 'measured' must cite a library-stats id")
        if ev["level"] == "cited" and not any(r["kind"] in CITED_KINDS and r["reliability"] == "V" for r in known_refs):
            errs.append(f"semantic: {path}: 'cited' needs a verified primary source (official, platform, academic or internal)")
        if ev["level"] == "practice":
            if not srcs:
                errs.append(f"semantic: {path}: 'practice' needs at least one source")
            elif known_refs and all(r["reliability"] == "NV" for r in known_refs) and not any(s in stats for s in srcs):
                errs.append(f"semantic: {path}: 'practice' cannot rest on unverified sources only")
    for sid in pb["evidence_notes"]["library_coverage"]:
        if sid not in stats:
            errs.append(f"semantic: evidence_notes.library_coverage: unknown stat {sid!r}")

    # readiness
    r = pb["readiness"]
    blocking = [m for m in r["missing"] if m["blocking"]]
    if r["level"] == "ready" and blocking:
        errs.append("semantic: readiness 'ready' cannot list blocking gaps")
    if r["level"] in ("partial", "not_ready") and not blocking:
        errs.append(f"semantic: readiness {r['level']!r} needs at least one blocking gap")
    mids = [m["id"] for m in r["missing"]]
    if len(set(mids)) != len(mids):
        errs.append("semantic: duplicate readiness gap id")
    if r["level"] == "ready":
        if any(ep["support"][b] == "planned" for b in ("layout",)):
            errs.append("semantic: readiness 'ready' with a planned default layout")
        high_absent = [s["id"] for s in pb["signals"] if s["importance"] == "high" and s["pipeline_support"] == "absent"]
        if high_absent:
            errs.append(f"semantic: readiness 'ready' but high-importance signals are absent: {high_absent}")
    # quality_evidence describes evidence about OUR clips of this type, never about other people's posts.
    judge_stats = {"lib_judge_overall", "lib_judge_by_method", "lib_judge_interview_vs_vlog", "b0_mini_run_automatic"}
    qe = r["quality_evidence"]
    if qe == "judge_only" and not judge_stats & set(pb["evidence_notes"]["library_coverage"]):
        errs.append("semantic: quality_evidence 'judge_only' needs a judge stat in library_coverage")
    if qe == "none" and judge_stats & set(pb["evidence_notes"]["library_coverage"]):
        errs.append("semantic: quality_evidence 'none' while a judge stat covers this type; use 'judge_only'")
    if qe in ("human_blind", "real_views"):
        errs.append(f"semantic: quality_evidence {qe!r}: no such data exists yet for our clips (0 human ratings, no view data)")

    # golden bench
    urls = [g["url"] for g in pb["golden_bench"]]
    if len(set(urls)) != len(urls):
        errs.append("semantic: duplicate golden bench url")
    return errs


def validate_playbook(path: Path, ctx: dict[str, dict]) -> list[str]:
    try:
        data = load_yaml(path)
    except yaml.YAMLError as exc:
        return [f"yaml: {exc}"]
    if not isinstance(data, dict):
        return ["yaml: top level must be a mapping"]
    errs = _schema_errors(Draft202012Validator(schema()), data)
    if errs:
        return errs
    return semantic_errors(data, ctx, path.stem)


def load_context(root: Path = HERE) -> tuple[dict[str, list[str]], dict[str, dict]]:
    results: dict[str, list[str]] = {}
    ctx: dict[str, dict] = {}
    for fname, key, fn in (
        ("references.yaml", "refs", validate_references),
        ("library-stats.yaml", "stats", validate_library_stats),
        ("brief-base.yaml", "base", validate_brief_base),
        ("reasons.yaml", "reasons", validate_reasons),
    ):
        try:
            errs, table = fn(load_yaml(root / fname))
        except (yaml.YAMLError, FileNotFoundError) as exc:
            errs, table = [f"yaml: {exc}"], {}
        results[fname] = errs
        ctx[key] = table
    return results, ctx


def cross_file_errors(playbooks: dict[str, dict], ctx: dict[str, dict]) -> list[str]:
    errs = []
    ids = set(schema()["$defs"]["playbook_id"]["enum"])
    if set(playbooks) != ids:
        errs.append(f"cross-file: playbook files {sorted(playbooks)} differ from the schema ids {sorted(ids)}")
    options = set(ctx["base"].get("playbook_id", {}).get("options", []))
    if options != ids:
        errs.append("cross-file: brief-base playbook_id options differ from the schema ids")
    orders = sorted(pb["readiness"]["launch_order"] for pb in playbooks.values())
    if orders != list(range(1, len(playbooks) + 1)):
        errs.append(f"cross-file: launch orders must be 1..{len(playbooks)} without gaps or repeats, got {orders}")
    seen: dict[str, str] = {}
    for pid, pb in playbooks.items():
        for g in pb["golden_bench"]:
            if g["url"] in seen:
                errs.append(f"cross-file: golden url used by both {seen[g['url']]} and {pid}")
            seen[g["url"]] = pid
    return errs


def validate_all(root: Path = HERE, *, check_code: bool = True, denylist: list[str] | None = None) -> dict[str, list[str]]:
    """Return {name: [errors]} for the catalogues, every playbook, the docs and the code."""
    results, ctx = load_context(root)
    playbooks: dict[str, dict] = {}
    for path in playbook_files(root):
        errs = validate_playbook(path, ctx)
        results[path.name] = errs
        if not errs:
            playbooks[path.stem] = load_yaml(path)
    if all(not results[f] for f in CATALOG_FILES) and len(playbooks) == len(playbook_files(root)):
        results["<cross-file>"] = cross_file_errors(playbooks, ctx)
    scanned = [*root.glob("*.yaml"), *root.glob("*.json")] + [root.parent / d for d in DOC_FILES]
    for path in scanned:
        if path.is_file():
            perrs = privacy_errors(path.read_text(encoding="utf-8"), denylist)
            name = path.name if path.parent == root else str(path.relative_to(root.parent))
            results.setdefault(name, [])
            results[name] += perrs
    if check_code and in_repository(root.parent):
        results["<code>"] = code_errors(root.parent)
    return results


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path, help="playbook files (default: everything)")
    parser.add_argument("--no-code", action="store_true", help="skip the code-coherence checks")
    args = parser.parse_args(argv)
    try:
        denylist = load_denylist()
    except FileNotFoundError as exc:
        print(f"FAIL privacy: {exc}")
        return 1
    if denylist is None:
        print(f"note privacy: {DENYLIST_ENV} is not set; only the generic privacy lint runs")
    if args.files:
        results, ctx = load_context()
        for p in args.files:
            errs = validate_playbook(p, ctx)
            errs += privacy_errors(p.read_text(encoding="utf-8"), denylist)
            results[p.name] = errs
        if not args.no_code and in_repository():
            results["<code>"] = code_errors()
    else:
        results = validate_all(check_code=not args.no_code, denylist=denylist)
    bad = 0
    for name, errs in results.items():
        if errs:
            bad += 1
            print(f"FAIL {name}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"ok   {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
