"""Tests for the editorial playbooks: the data validates, each rule bites, the code facts hold,
the docs are in sync and nothing private can slip into the public repository.

Run from the repository root:
    uv run --with pytest --with jsonschema --with pyyaml pytest playbooks/tests
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

import render_docs
import validate as v

PLAYBOOK_IDS = sorted(p.stem for p in v.playbook_files())


@pytest.fixture(scope="module")
def ctx() -> dict:
    results, context = v.load_context()
    assert all(not errs for errs in results.values()), results
    return context


@pytest.fixture()
def infopreneur() -> dict:
    return copy.deepcopy(v.load_yaml(v.HERE / "infopreneur_business.yaml"))


def errors(pb: dict, ctx: dict) -> list[str]:
    schema_errs = list(Draft202012Validator(v.schema()).iter_errors(pb))
    if schema_errs:
        return [f"schema: {e.message}" for e in schema_errs]
    return v.semantic_errors(pb, ctx, pb["id"])


def assert_rule(pb: dict, ctx: dict, fragment: str) -> None:
    errs = errors(pb, ctx)
    assert any(fragment in e for e in errs), f"expected an error containing {fragment!r}, got {errs}"


# ---------------------------------------------------------------- the real data is valid
def test_every_file_validates_with_code_checks():
    results = v.validate_all(check_code=True, denylist=None)
    bad = {name: errs for name, errs in results.items() if errs}
    assert not bad, bad


def test_ten_types_with_a_unique_launch_order():
    assert PLAYBOOK_IDS == sorted(v.schema()["$defs"]["playbook_id"]["enum"])
    orders = sorted(v.load_yaml(v.HERE / f"{pid}.yaml")["readiness"]["launch_order"] for pid in PLAYBOOK_IDS)
    assert orders == list(range(1, len(PLAYBOOK_IDS) + 1))


def test_founder_priorities_come_first():
    order = {pid: v.load_yaml(v.HERE / f"{pid}.yaml")["readiness"]["launch_order"] for pid in PLAYBOOK_IDS}
    assert [k for k, _ in sorted(order.items(), key=lambda kv: kv[1])][:3] == [
        "infopreneur_business", "personal_development", "podcast_interview",
    ]


def test_no_type_claims_ready_without_human_labels():
    stats = v.load_yaml(v.HERE / "library-stats.yaml")
    assert stats["snapshot"]["human_ratings"] == 0
    for pid in PLAYBOOK_IDS:
        pb = v.load_yaml(v.HERE / f"{pid}.yaml")
        assert pb["readiness"]["level"] != "ready", pid
        assert pb["selection"]["weights_status"] == "uncalibrated", pid
        assert pb["judge"]["calibration"]["status"] == "uncalibrated", pid


# ---------------------------------------------------------------- code coherence
@pytest.mark.skipif(not v.in_repository(), reason="needs the worker, API and migrations of the repository")
def test_code_snapshot_matches_the_code():
    assert v.code_errors() == []


@pytest.mark.skipif(not v.in_repository(), reason="needs the repository")
def test_code_facts_feed_the_snapshot_keys():
    facts = v.code_facts()
    assert set(facts) == set(v.CODE_SNAPSHOT)


def test_support_is_recomputed_from_the_runner(infopreneur, ctx):
    assert v.computed_support(infopreneur["edit_preset"]) == infopreneur["edit_preset"]["support"]
    infopreneur["edit_preset"]["support"]["hook_title"] = "supported"
    assert_rule(infopreneur, ctx, "edit_preset.support.hook_title")


def test_none_caption_theme_is_runner_only(infopreneur):
    # The runner sets "none" itself on shots whose source already has burned-in captions;
    # a campaign cannot choose it, so a playbook asking for it gets "partial", not "supported".
    assert "none" in v.CODE_SNAPSHOT["runner_caption_themes"]
    preset = infopreneur["edit_preset"]
    preset["captions"]["theme"] = "none"
    assert v.computed_support(preset)["captions"] == "partial"


def test_white_dip_is_what_the_runner_does_at_scene_joints(infopreneur):
    assert v.CODE_SNAPSHOT["runner_transitions"] == ["hard_cut", "white_dip"]
    assert v.computed_support(infopreneur["edit_preset"])["transitions"] == "supported"
    infopreneur["edit_preset"]["transitions"]["allowed"].append("reveal")
    assert v.computed_support(infopreneur["edit_preset"])["transitions"] == "partial"


def test_brief_base_matches_campaign_columns(ctx):
    stored = {k for k, f in ctx["base"].items() if f["stored_today"]}
    assert stored == set(v.CODE_SNAPSHOT["campaign_columns"])
    assert ctx["base"]["goal"]["kind"] == "text"  # the column is free text, never an enum


def test_reason_codes_include_the_golden_list(ctx):
    b0 = sorted(c for c, r in ctx["reasons"].items() if r["origin"] == "b0_golden")
    assert b0 == v.CODE_SNAPSHOT["golden_reasons"]


# ---------------------------------------------------------------- each semantic rule bites
def test_weights_must_sum_to_one(infopreneur, ctx):
    infopreneur["selection"]["criteria"][0]["weight"] += 0.05
    assert_rule(infopreneur, ctx, "weights sum")


def test_durations_stay_inside_pipeline_bounds(infopreneur, ctx):
    infopreneur["durations"]["min_s"] = 8
    assert_rule(infopreneur, ctx, "pipeline bounds")


def test_refused_effect_cannot_be_allowed(infopreneur, ctx):
    infopreneur["edit_preset"]["effects"]["banned"].remove("flash")
    assert_rule(infopreneur, ctx, "missing ['flash']")


def test_punch_in_guard_rails(infopreneur, ctx):
    eff = infopreneur["edit_preset"]["effects"]["allowed"][0]
    eff["min_gap_s"] = 3
    assert_rule(infopreneur, ctx, "min_gap_s below")
    eff["min_gap_s"] = 6
    eff["scale"] = 1.3
    assert_rule(infopreneur, ctx, "scale above")


def test_cited_needs_a_verified_primary_source(infopreneur, ctx):
    infopreneur["selection"]["criteria"][1]["evidence"] = {"level": "cited", "sources": ["highstyle_hooks"]}
    assert_rule(infopreneur, ctx, "'cited' needs a verified primary source")


def test_measured_needs_a_library_stat(infopreneur, ctx):
    infopreneur["selection"]["criteria"][2]["evidence"] = {"level": "measured", "sources": ["founder_hook_talk"]}
    assert_rule(infopreneur, ctx, "'measured' must cite a library-stats id")


def test_unknown_source_is_rejected(infopreneur, ctx):
    infopreneur["selection"]["criteria"][2]["evidence"]["sources"] = ["made_up_source"]
    assert_rule(infopreneur, ctx, "unknown source 'made_up_source'")


def test_unknown_reason_code_is_rejected(infopreneur, ctx):
    infopreneur["judge"]["checks"][0]["reason_code"] = "pas_terrible"
    assert_rule(infopreneur, ctx, "unknown reason_code")


def test_judge_must_check_the_ending(infopreneur, ctx):
    infopreneur["judge"]["checks"] = [c for c in infopreneur["judge"]["checks"] if c["reason_code"] != "fin_coupee"]
    assert_rule(infopreneur, ctx, "fin_coupee")


def test_type_field_cannot_shadow_a_base_field(infopreneur, ctx):
    field = copy.deepcopy(infopreneur["brief"]["fields"][0])
    field["key"] = "audience"
    infopreneur["brief"]["fields"].append(field)
    assert_rule(infopreneur, ctx, "duplicates a base field")


def test_text_field_needs_a_length_limit(infopreneur, ctx):
    del infopreneur["brief"]["fields"][0]["max_chars"]
    assert_rule(infopreneur, ctx, "text field needs max_chars")


def test_every_field_must_be_read_by_something(infopreneur, ctx):
    infopreneur["brief"]["fields"][0]["consumed_by"] = []
    assert_rule(infopreneur, ctx, "schema")


def test_a_type_brief_needs_specific_required_fields(infopreneur, ctx):
    for o in infopreneur["brief"]["base_overrides"]:
        o["required"] = False
    for f in infopreneur["brief"]["fields"]:
        f["required"] = False
    assert_rule(infopreneur, ctx, "at least two type-specific")


def test_ready_cannot_hide_a_blocking_gap(infopreneur, ctx):
    infopreneur["readiness"]["level"] = "ready"
    assert_rule(infopreneur, ctx, "cannot list blocking gaps")


def test_no_claim_of_human_or_view_evidence(infopreneur, ctx):
    infopreneur["readiness"]["quality_evidence"] = "human_blind"
    assert_rule(infopreneur, ctx, "no such data exists yet")


def test_hook_examples_never_model_an_invented_statistic(infopreneur, ctx):
    infopreneur["hooks"]["formulas"][0]["examples"]["fr"][1] = "Ce que 90 % des coachs ratent."
    assert_rule(infopreneur, ctx, "percentage")


def test_french_and_english_lists_stay_parallel(infopreneur, ctx):
    infopreneur["routing"]["cues"]["en"].pop()
    assert_rule(infopreneur, ctx, "fr/en lists differ")


def test_unknown_keys_are_refused(infopreneur, ctx):
    infopreneur["edit_preset"]["captions"]["max_words_per_group"] = 3
    assert_rule(infopreneur, ctx, "schema")


def test_duplicate_yaml_keys_are_refused(tmp_path):
    p = tmp_path / "dup.yaml"
    p.write_text("a: 1\na: 2\n", encoding="utf-8")
    with pytest.raises(yaml.constructor.ConstructorError):
        v.load_yaml(p)


# ---------------------------------------------------------------- privacy
def test_no_hash_list_of_private_tokens_is_shipped():
    assert not list(v.HERE.rglob("*.sha256")), "hashes of private tokens can be confirmed by guessing: keep them out"
    for path in v.HERE.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".json", ".py"}:
            assert not re.search(r"\b[0-9a-f]{64}\b", path.read_text(encoding="utf-8")), path


@pytest.mark.parametrize(
    "line",
    [
        "see /Users/someone/data/clip.mp4",
        "write to contact@example.com",
        "clip cf_0123456789abcdef",
        "job 123e4567-e89b-12d3-a456-426614174000",
        "post 7609063014037212438",
        "open ~/private/notes",
    ],
)
def test_generic_privacy_lint(line):
    assert v.privacy_errors(line, None)


def test_public_urls_and_handles_pass_the_generic_lint():
    assert v.privacy_errors("https://www.youtube.com/watch?v=abcdefghijk @[yourhandle] #tag", None) == []


def test_denylist_matches_without_printing_the_token(tmp_path, monkeypatch):
    secret = "Secret Prospect Name"
    f = tmp_path / "deny.txt"
    f.write_text(f"# private\n{secret}\nzz\n", encoding="utf-8")
    monkeypatch.setenv(v.DENYLIST_ENV, str(f))
    tokens = v.load_denylist()
    errs = v.privacy_errors("line one\nmentions secret   PROSPECT name here\n", tokens)
    assert errs and all(secret.lower() not in e.lower() for e in errs)
    assert "line 2" in errs[0]


def test_denylist_short_tokens_need_word_boundaries():
    assert v.privacy_errors("the ibra challenge", ["Ibra"])
    assert not v.privacy_errors("vibrant colours", ["Ibra"])


def test_missing_denylist_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv(v.DENYLIST_ENV, str(tmp_path / "missing.txt"))
    with pytest.raises(FileNotFoundError):
        v.load_denylist()


def test_gitignore_keeps_private_lists_out():
    rules = (v.HERE / ".gitignore").read_text(encoding="utf-8")
    assert "*denylist*" in rules and ".private*" in rules


# ---------------------------------------------------------------- docs stay in sync with the data
def test_generated_doc_blocks_are_up_to_date():
    for path, update in ((render_docs.DOC, render_docs.updated_document), (render_docs.BRAIN, render_docs.updated_brain)):
        current = path.read_text(encoding="utf-8")
        assert update(current) == current, f"{path.name} is stale: run python playbooks/render_docs.py"


def test_bench_urls_in_the_architecture_note_match_the_playbooks():
    doc = render_docs.BRAIN.read_text(encoding="utf-8")
    in_doc = set(re.findall(r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}", doc))
    in_yaml = {g["url"] for pid in PLAYBOOK_IDS for g in v.load_yaml(v.HERE / f"{pid}.yaml")["golden_bench"]}
    assert in_doc == in_yaml


def test_each_type_proposes_three_to_five_bench_videos():
    for pid in PLAYBOOK_IDS:
        bench = v.load_yaml(v.HERE / f"{pid}.yaml")["golden_bench"]
        assert 3 <= len(bench) <= 5, pid


def test_docs_mention_every_type():
    guide = render_docs.DOC.read_text(encoding="utf-8")
    for pid in PLAYBOOK_IDS:
        assert f"`{pid}`" in guide, pid


def test_docs_contain_the_required_sections():
    brain = render_docs.BRAIN.read_text(encoding="utf-8")
    for heading in ("## 2. Les données", "## 3. Où chaque donnée est consultée", "## 4. La boucle d'apprentissage",
                    "## 5. Ce qu'il ne faut pas construire", "## 6. Le plan d'intégration", "## 7. Les niveaux d'effort",
                    "## 8. Ce que je contredis"):
        assert heading in brain, heading


def test_repository_paths_exist():
    # The docs refer to these files: they must exist where the docs say.
    root = Path(v.REPO)
    for rel in ("playbooks/brief-base.yaml", "playbooks/reasons.yaml", "playbooks/references.yaml",
                "playbooks/library-stats.yaml", "playbooks/schema.json", "docs/playbooks.md", "docs/second-brain.md"):
        assert (root / rel).is_file(), rel
