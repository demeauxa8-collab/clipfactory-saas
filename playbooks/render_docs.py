#!/usr/bin/env python3
"""Render the generated parts of docs/playbooks.md and docs/second-brain.md from the playbook YAML files.

Usage (from the repository root):
    uv run --with jsonschema --with pyyaml python playbooks/render_docs.py          # rewrite the generated blocks
    uv run --with jsonschema --with pyyaml python playbooks/render_docs.py --check  # exit 1 if a doc is stale

Only the text between BEGIN/END markers is generated: the per-type cards of the guide and the golden-bench
table of the architecture note. Everything else is written by hand.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import validate as v

DOC = v.REPO / "docs/playbooks.md"
BEGIN = "<!-- BEGIN GENERATED: playbook cards (python playbooks/render_docs.py) -->"
END = "<!-- END GENERATED: playbook cards -->"
BRAIN = v.REPO / "docs/second-brain.md"
BENCH_BEGIN = "<!-- BEGIN GENERATED: golden bench (python playbooks/render_docs.py) -->"
BENCH_END = "<!-- END GENERATED: golden bench -->"
PURPOSE_FR = {"nominal": "cas nominal", "stress": "cas difficile", "expected_failure": "échec attendu"}
RISK_FR = {"low": "faible", "medium": "moyen", "high": "élevé"}

LEVEL_FR = {"ready": "prêt", "partial": "partiel", "not_ready": "pas prêt"}
SUPPORT_FR = {"supported": "fait aujourd'hui", "partial": "moteur seulement", "planned": "à construire"}
QUALITY_FR = {"none": "aucune", "judge_only": "juge automatique seulement", "human_blind": "notes humaines", "real_views": "vues réelles"}
EVIDENCE_FR = {"measured": "mesuré", "cited": "cité", "practice": "pratique", "hypothesis": "hypothèse"}
IMPORTANCE_FR = {"high": "forte", "medium": "moyenne", "low": "faible"}
SIGNAL_SUPPORT_FR = {"supported": "lu", "partial": "en partie", "absent": "absent"}
USE_FR = {"opening_line": "phrase d'ouverture", "hook_title": "titre écrit", "both": "les deux"}
FIT_FR = {"strong": "forte", "ok": "correcte", "weak": "faible"}
SEVERITY_FR = {"fatal": "bloquant", "major": "majeur", "minor": "mineur"}
LAYOUT_FR = {
    "locked_face": "visage verrouillé", "fit_blur": "image entière sur fond flouté", "screen_focus": "zone d'écran",
    "source_safe": "image entière avec bandes", "follow_active_speaker": "locuteur actif",
    "split_stack_two": "deux visages empilés", "facecam_over_game": "facecam au-dessus du jeu",
}
PACE_FR = {"natural": "naturel", "tight": "resserré", "aggressive": "très resserré"}


def _ev(ev: dict) -> str:
    return EVIDENCE_FR[ev["level"]]


def _fr(x: float) -> str:
    """French decimal comma for numbers shown in the guide."""
    return f"{x:g}".replace(".", ",")


def card(pb: dict, base: dict) -> str:
    r = pb["readiness"]
    ep = pb["edit_preset"]
    out: list[str] = []
    out.append(f"### {r['launch_order']}. {pb['label']['fr']} — `{pb['id']}`")
    out.append("")
    out.append(f"**Préparation : {LEVEL_FR[r['level']]}** · preuve de qualité de nos clips : {QUALITY_FR[r['quality_evidence']]} · version {pb['playbook_version']} ({pb['status']})")
    out.append("")
    out.append(pb["definition"]["fr"])
    out.append("")
    out.append(f"- **Ce qu'on sait servir aujourd'hui :** {r['scope_today']['fr']}")
    out.append(f"- **Pourquoi ce niveau :** {r['reason']['fr']}")
    blocking = [m for m in r["missing"] if m["blocking"]]
    others = [m for m in r["missing"] if not m["blocking"]]
    if blocking:
        out.append("- **Bloquant :** " + " ; ".join(f"{m['description']['fr']} ({m['effort']})" for m in blocking))
    if others:
        out.append("- **À faire ensuite :** " + " ; ".join(f"{m['description']['fr']} ({m['effort']})" for m in others))
    out.append("")
    out.append("**Quand choisir ce type.** Indices : " + " · ".join(c.rstrip(".") for c in pb["routing"]["cues"]["fr"]) + ".")
    for n in pb["routing"]["neighbours"]:
        out.append(f"- vers `{n['type']}` : {n['rule']['fr']}")
    out.append("")
    out.append("**Signaux.** " + " · ".join(
        f"{s['id']} ({IMPORTANCE_FR[s['importance']]}, {SIGNAL_SUPPORT_FR[s['pipeline_support']]})" for s in pb["signals"]
    ))
    out.append("")
    out.append("**Brief propre au type.** " + pb["brief"]["intro"]["fr"])
    out.append("")
    out.append("| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |")
    out.append("|---|---|---|---|---|")
    for o in pb["brief"]["base_overrides"]:
        b = base[o["key"]]
        out.append(f"| `{o['key']}` (commun) — {b['label']['fr']} | {'oui' if o['required'] else 'non'} | {b['kind']} | {'oui' if b['stored_today'] else 'non'} | {', '.join(b['consumed_by'])} |")
    for f in pb["brief"]["fields"]:
        form = f["kind"] + (f" : {', '.join(f['options'])}" if "options" in f else "")
        out.append(f"| `{f['key']}` — {f['label']['fr']} | {'oui' if f['required'] else 'non'} | {form} | non | {', '.join(f['consumed_by'])} |")
    out.append("")
    out.append("**Grille de sélection** (poids non calibrés, somme 1) : " + " · ".join(
        f"{c['label']['fr']} {_fr(c['weight'])} ({_ev(c['evidence'])})" for c in pb["selection"]["criteria"]
    ) + ".")
    out.append("")
    out.append("**Exclusions :** " + " ; ".join(
        f"{e['label']['fr']} ({'refus' if e['severity'] == 'reject' else 'pénalité'}, `{e['reason_code']}`)"
        for e in pb["selection"]["exclusions"]
    ) + ".")
    out.append("")
    d = pb["durations"]
    wanted = f" ; la pratique irait jusqu'à {d['wanted_max_s']} s" if "wanted_max_s" in d else ""
    out.append(f"**Durée :** {d['min_s']} à {d['max_s']} s, idéal {d['ideal_s']} s{wanted} ({_ev(d['evidence'])}). {d['note']['fr']}")
    out.append("")
    out.append("**Structures :** " + " · ".join(
        f"{s['label']['fr']} ({'principale' if s['fit'] == 'primary' else 'secondaire' if s['fit'] == 'secondary' else 'à éviter'})"
        for s in pb["structures"]
    ) + ".")
    out.append("")
    out.append("**Accroches :**")
    for h in pb["hooks"]["formulas"]:
        out.append(f"- {h['label']['fr']} — {USE_FR[h['use']]}, force {FIT_FR[h['fit']]} ({_ev(h['evidence'])}) : « {h['examples']['fr'][0]} »")
    out.append("")
    out.append("**Ouverture :**")
    out += [f"- {rl['rule']['fr']}" for rl in pb["hooks"]["opening_rules"]]
    out.append("")
    out.append("**Fin :**")
    out += [f"- {rl['rule']['fr']}" for rl in pb["hooks"]["ending_rules"]]
    out.append("")
    theme = ep["captions"]["theme"]
    words = v.CODE_SNAPSHOT["theme_max_words"].get(theme)
    words_txt = f", {words} mots par groupe" if words else ""
    effects = ", ".join(
        f"{a['id']} ×{a['max_per_clip']} au plus, un toutes les {_fr(a['min_gap_s'])} s, échelle {_fr(a['scale'])}"
        for a in ep["effects"]["allowed"]
    ) or "aucun"
    ht = ep["hook_title"]
    hook = f"oui, {ht['max_words']} mots au plus, de {_fr(ht['show_from_s'])} à {_fr(ht['show_until_s'])} s" if ht["enabled"] else "non"
    out.append("**Montage :**")
    out.append("")
    out.append("| Bloc | Préréglage | Aujourd'hui |")
    out.append("|---|---|---|")
    alts = ", ".join(LAYOUT_FR[a] for a in ep["layout"]["alternatives"])
    out.append(f"| Mise en page | {LAYOUT_FR[ep['layout']['default']]} (sinon : {alts}) | {SUPPORT_FR[ep['support']['layout']]} |")
    out.append(f"| Sous-titres | thème `{theme}`{words_txt} | {SUPPORT_FR[ep['support']['captions']]} |")
    out.append(f"| Titre écrit | {hook} | {SUPPORT_FR[ep['support']['hook_title']]} |")
    out.append(f"| Rythme | {PACE_FR[ep['pace']]} | {SUPPORT_FR[ep['support']['pace']]} |")
    out.append(f"| Effets | {effects} | {SUPPORT_FR[ep['support']['effects']]} |")
    out.append(f"| Transitions | {', '.join(ep['transitions']['allowed'])} | {SUPPORT_FR[ep['support']['transitions']]} |")
    out.append(f"| Son | musique {ep['audio']['music']}, effets sonores {ep['audio']['sfx']}, -14 LUFS | {SUPPORT_FR[ep['support']['audio']]} |")
    out.append("")
    out.append(ep["layout"]["description"]["fr"])
    out.append("")
    out.append("**Juge :**")
    for c in pb["judge"]["checks"]:
        out.append(f"- {c['question']['fr']} — {SEVERITY_FR[c['severity']]}, `{c['reason_code']}`, {c['method']}")
    out.append("")
    out.append("**Plateformes et campagnes :**")
    for p in pb["platform_rules"]:
        out.append(f"- {p['platform']} : {p['rule']['fr']}")
    out.append("- Exigences fréquentes : " + " ; ".join(pb["clipping_campaigns"]["typical_requirements"]["fr"]) + ".")
    out.append("- Refus fréquents : " + " ; ".join(pb["clipping_campaigns"]["typical_rejections"]["fr"]) + ".")
    out.append(f"- {pb['clipping_campaigns']['notes']['fr']}")
    out.append("")
    out.append("**Banc golden proposé :** " + " · ".join(
        f"[{g['channel']}]({g['url']}) ({g['language']}, {g['purpose']})" for g in pb["golden_bench"]
    ))
    out.append("")
    out.append(f"**Limites des preuves.** {pb['evidence_notes']['limits']['fr']}")
    out.append("")
    return "\n".join(out)


def overview(playbooks: list[dict]) -> str:
    rows = ["| Ordre | Type | Préparation | Preuve de qualité | Ce qu'on sait servir aujourd'hui |", "|---|---|---|---|---|"]
    for pb in playbooks:
        r = pb["readiness"]
        rows.append(f"| {r['launch_order']} | {pb['label']['fr']} (`{pb['id']}`) | {LEVEL_FR[r['level']]} | {QUALITY_FR[r['quality_evidence']]} | {r['scope_today']['fr']} |")
    return "\n".join(rows)


def render() -> str:
    _, ctx = v.load_context()
    playbooks = sorted((v.load_yaml(p) for p in v.playbook_files()), key=lambda pb: pb["readiness"]["launch_order"])
    parts = [BEGIN, "", "## Vue d'ensemble", "", overview(playbooks), "", "## Les fiches, dans l'ordre de lancement", ""]
    parts += [card(pb, ctx["base"]) for pb in playbooks]
    parts.append(END)
    return "\n".join(parts)


def render_bench() -> str:
    playbooks = sorted((v.load_yaml(p) for p in v.playbook_files()), key=lambda pb: pb["readiness"]["launch_order"])
    rows = [BENCH_BEGIN, "", "| Type | Vidéo publique proposée | Langue | Rôle dans le banc | Risque de droits | Ce qu'elle teste |", "|---|---|---|---|---|---|"]
    for pb in playbooks:
        for g in pb["golden_bench"]:
            rows.append(
                f"| `{pb['id']}` | [{g['channel']}]({g['url']}) | {g['language']} | {PURPOSE_FR[g['purpose']]} | "
                f"{RISK_FR[g['rights_risk']]} | {g['why']['fr']} |"
            )
    rows += ["", BENCH_END]
    return "\n".join(rows)


def _replace(text: str, begin: str, end: str, block: str) -> str:
    start, stop = text.index(begin), text.index(end) + len(end)
    return text[:start] + block + text[stop:]


def updated_document(text: str) -> str:
    return _replace(text, BEGIN, END, render())


def updated_brain(text: str) -> str:
    return _replace(text, BENCH_BEGIN, BENCH_END, render_bench())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if a generated block is stale")
    args = parser.parse_args(argv)
    stale = 0
    for path, update in ((DOC, updated_document), (BRAIN, updated_brain)):
        current = path.read_text(encoding="utf-8")
        fresh = update(current)
        name = path.relative_to(v.REPO)
        if args.check:
            if fresh != current:
                print(f"{name} is stale: run python playbooks/render_docs.py")
                stale += 1
            else:
                print(f"ok   {name} is up to date")
        elif fresh != current:
            path.write_text(fresh, encoding="utf-8")
            print(f"wrote {name}")
        else:
            print(f"ok   {name} unchanged")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main(sys.argv[1:]))
