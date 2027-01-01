# Pipeline V1 — story-first

Source de vérité du worker. Le code dans `apps/worker/` doit suivre exactement ce qui est ici. Modifications de logique passent par un update de ce doc avant de toucher au code.

> **Mise à jour du 21/12/2026** : les faits périmés relevés par l'audit du pipeline (bug B13) sont corrigés ci-dessous — rendu EDL appelé pour chaque clip depuis la PR #8, ASR OpenRouter `openai/whisper-large-v3`, modèles lus dans `apps/worker/models.lock.toml`, poids réels du score, joints et finition du rendu. Les noms de modèles « validés » en juillet (gemini-2.5-flash) sont historiques : le lock fait foi.

> **Décision majeure (2026-05-22)** : abandon de la pipeline single-window au profit d'une pipeline **story-first** qui peut produire un clip composé de plusieurs segments éloignés dans la vidéo source. Voir `docs/global-video-understanding.md` pour la justification produit. Cette pipeline-ci est la spec d'exécution.

---

## Modèle de données : clip = liste de segments

Un clip n'est plus `{start, end}`. C'est une **liste ordonnée de segments** :

```json
{
  "title": "Il achete une Lambo... et la detruit 10 min apres",
  "hook": "Il venait juste d'acheter cette Lamborghini.",
  "segments": [
    { "role": "setup",    "start": 118.4, "end": 135.0 },
    { "role": "payoff",   "start": 752.0, "end": 779.0 }
  ],
  "rationale": "Contraste fort entre achat recent et accident."
}
```

Cas dégénéré : `len(segments) == 1` → comportement single-window équivalent à l'ancienne V1.

Contraintes produit :

| Règle | Valeur |
| --- | ---: |
| Segments min | 1 |
| Segments max | 3 |
| Durée min segment | 3 s |
| Durée max segment | 30 s |
| Durée totale clip | 12-60 s |
| Premier segment | doit poser contexte/hook |
| Dernier segment | doit contenir payoff/preuve visuelle |

---

## Deux chemins, choisi sur la durée

```
duration_seconds
   < 300 (5 min)       →  PIPELINE SIMPLE   (12 étapes, single-window)
   ≥ 300              →  PIPELINE STORY    (16 étapes, multi-segments possible)
```

Le `run_job()` décide à l'étape 4 quel chemin prendre selon la durée mesurée. Les deux chemins partagent le **même format de sortie** (`clips.segments jsonb`), donc tout en aval (render, upload, DB) est commun.

`SELECTION_METHOD` remplace ces deux chemins, après la transcription, par une seule méthode quelle que soit la durée : `editorial`, `montage` ou `v4` (plus bas). `legacy`, la valeur par défaut, est ce qui est décrit ici.

---

## Lifecycle status `jobs.status`

```
queued
  → downloading      (étapes 1-3)
  → transcribing     (étape 4)
  → analyzing        (étapes 5-10)
  → rendering        (étapes 11-14)
  → completed | failed | canceled
```

`current_step` est plus fin et reflète l'étape exacte (`validate_url`, `video_map`, `verify_arcs`, `render_montage`, etc.).

---

## Pipeline simple (vidéos < 5 min)

| # | Étape | Détail |
| ---: | --- | --- |
| 1 | validate_url | scheme http/https, host dans whitelist (`youtube.com`, `youtu.be`, `vimeo.com`) |
| 2 | download | yt-dlp (version épinglée dans `requirements.lock`), jusqu'à **1080p** (`SOURCE_MAX_HEIGHT`), H.264 d'abord puis tout codec MP4 ; un échec est classé (`[login_required]`, `[unavailable]`, `[geo_restricted]`, `[http_403]`…) en tête de `jobs.error_message` |
| 3 | probe | ffprobe → `duration_seconds` |
| 4 | check_plan + reserve_clips | si dur > plan.max → fail. Réserve les clips demandés, ou ce qui reste au compte. |
| 5 | upload_source | seulement avec un stockage distant ET `KEEP_SOURCES=true` (clé `sources/{user_id}/{job_id}/{attempt}.mp4`) ; sinon la source reste locale et est supprimée en fin de tentative |
| 6 | transcribe | **OpenRouter `openai/whisper-large-v3`** (`ASR_BACKEND=openrouter`, défaut et prod), `verbose_json`, `timestamp_granularities=["word","segment"]` : on garde les mots horodatés ET les **phrases ponctuées** (ce sont elles qui donnent les frontières de coupe). Repli documenté : OpenAI `whisper-1` si `ASR_FALLBACK_TO_OPENAI` et `OPENAI_API_KEY` (arrêt annoncé le 26/02/2027). Audio extrait en mp3 mono 16 kHz. Au-delà de 30 min (`pipeline/asr_chunks.py`) : morceaux de 20-25 min coupés dans un silence mesuré, 6 s de recouvrement de chaque côté, rejoints en alignant les mots par leur texte (plafond d'envoi : 25 Mo, soit 52 min) ; une phrase coupée par le joint redevient une seule phrase ; un morceau sans parole est accepté. Chaque essai nomme le seul fournisseur autorisé à répondre (`STT_PROVIDER_TRIES` : DeepInfra, DeepInfra, puis Together) et le journal dit lequel a répondu (`transcribe.request`), lequel a échoué (`transcribe.refused`, `transcribe.unreachable`) et avertit quand c'est le dernier recours qui a répondu (`transcribe.last_resort_provider`) : laissé libre, OpenRouter passe la demande à Together sans le dire dès que DeepInfra répond 429 (85 demandes du labo, lu dans son propre registre), et sur une même source bruyante Together a perdu 500 mots sur 2 771 (mesuré le 22/12/2026 ; l'horloge des mots de Groq recule et se chevauche). La langue envoyée est toujours un code connu de Whisper (`pipeline/asr_languages.py`). Échec → `transcription_failed`, crédits rendus. Post-process : fusion des élisions françaises ("J","ai" → "J'ai") et réparation des mots de durée nulle |
| 7 | select_segments | Modèle texte du lock (`stages.text`, aujourd'hui `google/gemini-3.8-flash`, surcharge `PRIMARY_TEXT_MODEL`) : retourne 5-8 segments candidats `{start, end, hook, emotion, transcript_excerpt, why, suggested_title, suggested_hook}`, puis ancrage strict sur les mots cités (même règle d'or que le chemin story) |
| 8 | verify_segments | string match transcript_excerpt vs transcript réel (fuzzy ratio ≥ 0.7 sur la fenêtre). Drop hallucinations. |
| 9 | extract_frames + deep_vision | frames par segment, modèle `stages.vision_deep` du lock : JSON `{decor, person_visible, energy, action, proof_objects, problems, visual_score, face_center_x, burned_captions}` |
| 10 | score_and_pick | **même score que le chemin story** (`score.score_arc`, poids ci-dessous). Garde une réserve classée pour remplacer un rendu refusé. |
| 11 | render | même moteur que le chemin story : EDL compilée par IDs de mots (`clip_render` → `edl` → `edl_render`), une passe FFmpeg, 1080x1920 |
| 12 | captions + upload + save + finalize | sous-titres ASS depuis les occurrences de l'EDL, stockage (local en prod), insert clips, débit final, coûts |

---

## Pipeline story-first (vidéos ≥ 5 min)

| # | Étape | Détail |
| ---: | --- | --- |
| 1 | validate_url | idem |
| 2 | download | idem |
| 3 | probe | idem |
| 4 | check_plan + reserve_clips | idem |
| 5 | upload_source | idem |
| 6 | transcribe | idem |
| 7 | **scene_detection + frame_sampling** | FFmpeg `select='gt(scene,0.4)'` + sampling régulier. Cap selon durée : `<10min→80`, `10-30→150`, `>30→220` frames |
| 8 | **build_video_map** | Modèle `stages.vision_cheap` du lock (aujourd'hui `qwen/qwen3-vl-30b-a3b-instruct`, surcharge `VISION_CHEAP_MODEL`), prompt = `VIDEO_MAP_SYSTEM_PROMPT` + frames + transcript résumé. Sortie : `{video_summary, events[]}` 20-40 events avec `{id, start, end, decor, people, objects, action, transcript_summary, visual_importance, narrative_role}` |
| 9 | **detect_story_arcs** | Modèle texte primary (env `PRIMARY_TEXT_MODEL`) sur video_map + transcript_lines + campaign. Sortie montage-v2 : 8-12 arcs de 1-3 segments `{title, arc_type, segments[], viral_reason, estimated_retention, continuity_risk, link_reason, campaign_fit, campaign_fit_reason}` |
| 9b | **anchor_arcs** (2026-08-07) | `boundaries.anchor_arcs_to_transcript()` : retrouve dans le transcript les mots que le modèle a CITÉS et recale la fenêtre dessus (appariement flou ±15 s), puis étend la fin pour englober `payoff_line`. **C'est ici qu'on cesse de croire les timestamps du LLM** — voir l'encadré ci-dessous. |
| 10 | **verify_arcs** | Pour chaque arc, pour chaque segment : checker que les mots du transcript dans `[start, end]` existent vraiment. Sinon drop l'arc entier. ⚠️ Vérifie le CONTENU, pas la POSITION : sans l'étape 9b, une dérive de 8 s passait avec un ratio de 1.0. |
| 11 | **deep_vision** sur top 5 | 5 arcs présélectionnés (diversité MMR avant le plafond). Pour chaque segment : 2-5 frames 512 px, modèle `stages.vision_deep` du lock : decor/action/preuves, `visual_score`, `face_center_x`, `burned_captions`. |
| 12 | **score_and_pick_arcs** | poids réels de `score.py` (voir section Scoring). Classement complet gardé en réserve : un rendu refusé est remplacé par le suivant. |
| 13 | render | Pour chaque candidat, dans l'ordre : garde anti-noir par segment ; cadrage PAR SEGMENT (face-crop 9:16 centré sur `face_center_x`, ou fit+blur pour les écrans et les sources déjà sous-titrées) ; **entrée de chaque plan** (80 ms de silence si l'écart ASR le permet, sinon attaque mesurée sur l'énergie audio, jamais la fin du mot précédent) ; joints (fondu blanc 0,10 s si changement de scène, coupe sèche sinon ; fondus audio de 40 ms dans le silence, 8 ms anti-clic sur la parole) ; EDL compilée par IDs de mots (`clip_render.prepare_candidate_edit` → `edl.compile_edit_intent`) puis **une seule passe FFmpeg** (`edl_render`) : libx264 High CRF 18, AAC 192 kb/s, loudnorm en deux passes à -14 LUFS / -1 dBTP ; QC média (`validate_rendered_clip`, mesure LUFS et true peak) |
| 14 | captions | Construites depuis les occurrences de mots de l'EDL (timeline finale exacte, rejouables) ; aucune couche ajoutée sur un plan dont la source a déjà des sous-titres incrustés. ASS burn-in. |
| 14b | clip_judge (option) | `CLIP_JUDGE_ENABLED=true` : juge vidéo natif en **observation** ; verdict écrit dans le manifeste et `clips.segments`, ne bloque jamais |
| 15 | upload + save | clé `clips/{user_id}/{job_id}/{attempt}/{idx}.mp4` + manifeste JSON. Insert clips avec `segments jsonb` (fenêtres compilées, `link_reason`, `campaign_fit_reason`) ; `duration_seconds` = durée montée (somme des segments). |
| 16 | finalize | debit final, cost log (transcription + video_map_cost + arcs_text_cost + deep_vision_cost + render_seconds + storage). |

---

## Sélection éditoriale (`SELECTION_METHOD=editorial`, méthode B1)

Option derrière un réglage ; **`legacy` reste le défaut** tant que le banc golden n'a pas tranché. Elle remplace les étapes 7-12 (simple) / 8-12 (story) par la méthode B de l'expérience d'octobre (4 clips publiables sur 6 contre 2 pour le sélecteur d'arcs, mêmes modèles) ; le rendu (étapes 13-15) est partagé à l'identique.

| # | Étape | Détail |
| ---: | --- | --- |
| E1 | index de phrases | `pipeline/phrases.py` : ponctuation des segments ASR alignée sur les mots (difflib), ponctuation portée par les mots quand l'ASR la garde (large-v3) ; une phrase se ferme sur `. ? ! …`, ou après 100 mots / 48 s au premier silence > 0,28 s (alors non terminale). Moins de 20 % de phrases terminales → repli `legacy` (journalisé). |
| E3 | sélection | modèle `stages.text` ; il lit `P12 [6.4s; terminal=True; clock_valid=True] texte…` et répond 8 candidats en **IDs de phrases** (jamais de secondes), 22-58 s, ≤ 2 segments, fin sur une phrase terminale. Prompt de la méthode B mot pour mot (langue du hook = langue de la source ; brief déclaré comme donnée). |
| E2 | validation + réparation | `pipeline/boundary_repair.py` : fin non terminale ou sur un connecteur → prolonger jusqu'à la phrase terminale suivante (≤ 58 s, sans franchir une pause > 1,2 s), sinon raccourcir, sinon rejet ; ouverture sur « et / mais / donc / alors / car / parce / puisque / sinon / and / but / so / because / or » → reprendre la phrase précédente, sinon commencer à la suivante, sinon rejet ; 18-60 s ; mots sans durée → rejet. |
| E3 | audit | second appel texte séparé (prompt d'audit de la méthode B, mot pour mot) sur les seuls extraits : approuvé ou non, score 0-100, accroche 0-4. Les candidats sont rendus dans l'ordre (approuvé, score). |
| — | garde-fous audio | coupe suivie d'un trou ASR > 1,5 s où l'audio parle encore → raccourcir ou écarter ; fin sans pause naturelle (≥ 100 ms à -18 dB) → essayer la ou les deux phrases terminales suivantes, sinon garder ; avec une pause, la coupe se place 60 ms dedans. |
| — | tours | jusqu'à deux re-sélections avec retour : clips gardés (en IDs de phrases) et rejets motivés ; recouvrement > 20 % des mots avec un clip gardé = doublon ; au plus 3 rendus par clip demandé. |

Chaque clip garde son dossier éditorial (`clips.segments[].editorial` : tour, plages proposées et retenues, réparations, audit) ; `score_breakdown` = score d'audit et note d'accroche. Le job écrit un artefact `editorial` (entonnoir par tour).

---

## Le monteur (`SELECTION_METHOD=montage`)

Option derrière un réglage, éteinte par défaut. La chaîne travaille comme un clippeur : elle note les moments de l'épisode, monte chacun avec sa propre structure, regarde le résultat avec les yeux d'un inconnu, retouche, et livre les meilleurs. Rendu (étapes 13-15) partagé avec les autres méthodes ; outils de montage dans `pipeline/treatments.py`.

| # | Étape | Détail |
| ---: | --- | --- |
| M1 | propositions | `clauses.py`. Le transcript est découpé sur l'horloge des mots : fin de phrase, pause ≥ 0,45 s, virgule ou respiration ≥ 0,2 s après 5 s, 8,5 s au plus. L'ASR colle souvent le silence au mot suivant (« dans » qui dure 1,7 s) : `pause_after` le retrouve d'après la longueur normale du mot. Moins de 20 propositions → repli `legacy` (journalisé). |
| M2 | repérage | `moment_scout.py`. Un appel sur tout l'épisode : 12 moments en **identifiants de propositions**, avec leur type, la question qu'un inconnu se pose, l'endroit de la réponse, une note d'arrêt de 0 à 10. La courbe « le plus rejoué » de YouTube est montrée par des ▲ et pèse un peu dans le classement. Le code trie : au plus deux moments du même type, jamais la promotion de l'intervenant, jamais deux fois la même histoire. |
| M3 | montage | `montage_editor.py`. Un appel par moment (clips demandés + 2, en parallèle), chacun avec **une structure différente** : fin au début, mot caché, question suspendue, plongée, contraste, escalade, aveu direct, boucle. Le modèle lit l'extrait mot par mot, réfléchit (question, réponse, ce que vit le spectateur, où il partirait), puis écrit les plans en **numéros de mots** et pose les outils : zoom, image figée, mot bipé, étiquette, son, passage, mot grossi, vitesse. |
| M4 | règles du montage | En code : le premier plan ne donne pas la réponse (ni son dernier mot, ni plus de 60 % de ses mots, sauf bip) ; un mot bipé s'entend en clair plus loin ; la réponse est dans le clip ; il s'arrête sur une fin de phrase, au plus 2,5 s après elle ; 9 à 45 s, 14 plans au plus. Pas de bloc de plus de 9 s que personne n'a coupé ; pas de coupe juste après un article ou une préposition ; rien plus de 4 s après la réponse ; pas de fin là où la voix continue sans transcription (marquée `[inaudible]`). Zooms, sons et mots grossis tombent sur un mot plein. Un refus repart une fois au modèle avec la raison en clair ; au second essai, ce qui rend le clip seulement moins bon est toléré ou coupé par le code. Les outils en trop sont retirés, pas refusés. Une image immobile plus de 4,5 s reçoit un zoom coupé. |
| M5 | accroche | `written_hook.py`. Deux lignes de 38 caractères au plus ; **tout nombre écrit, en chiffres ou en lettres, doit être prononcé dans le clip** ; jamais celui de la réponse ; ni salutation, ni emoji, ni hashtag, ni points de suspension. Trop longue → pas affichée, jamais tronquée. |
| M6 | contrôle du sens | `montage_check.py`. Un second appel lit l'extrait puis le montage : chaque accroche est fidèle, exagérée, inventée ou révèle la chute ; les étiquettes sont-elles vraies ; le montage garde-t-il le sens ; se comprend-il seul. les raccords forment-ils des phrases correctes. Un clip critiqué repart une fois au monteur avec la raison, avant tout rendu. Sens changé, incompréhensible ou avis manquant → jamais rendu. |
| M7 | rendu et visionnage | Meilleur score d'abord ; recouvrement > 35 % avec un clip gardé = doublon. Un outil que l'image ne permet pas est retiré et noté ; un bip impossible refuse le clip. `clip_review.py` : un modèle qui voit et entend regarde le fichier fini comme un inconnu (à quelle seconde il part, pourquoi, quatre notes, une correction). |
| M8 | retouche et livraison | Sous 8/10, le monteur reçoit les mots du spectateur et refait le clip une fois ; la version la mieux notée reste. Livraison du meilleur au moins bon. S'il manque des clips, les moments suivants prennent la place (3 lots au plus). |

Modèles : `MONTAGE_SCOUT_MODEL`, `MONTAGE_EDITOR_MODEL`, `MONTAGE_JUDGE_MODEL` (vides = modèle texte principal), `MONTAGE_RETOUCH_MODEL` (vide = celui du monteur), `MONTAGE_VIEWER_MODEL` (vide = modèle du juge vidéo) ; `MONTAGE_EDITOR_EFFORT` (`medium`) ; `MONTAGE_RETOUCHES` (0 à 2, défaut 1). Chaque clip garde son dossier (`clips.segments[].montage` : moment, structure, réflexion, plans et outils, accroches, avis du contrôle, avis du spectateur, `method: montage_v2`) ; le job écrit les moments trouvés, les refus et les retouches dans l'artefact `editorial`.

---

## Le monteur V4 (`SELECTION_METHOD=v4`)

Chaque histoire est livrée en **deux versions** au plus, et le client garde celle qu'il préfère. Elle n'en a qu'une quand l'autre a été refusée ou n'a pas pu être rendue. Le code est dans `pipeline/v4/` ; la docstring de chaque fichier dit pourquoi il existe et sur quelle mesure il s'appuie. Les modèles nomment des mots, des images et des formes ; **le code possède les temps, les cadrages et toute règle qui se mesure**.

| # | Étape (`current_step`) | Fichier | Ce qui s'y décide |
| ---: | --- | --- | --- |
| V0 | mesures (`edit_watch`) | `episode.py`, `material.py`, `loudness.py` | Plans, visages, silences, bruits hors des mots, place exacte de chaque mot. Aucun modèle payant. C'est tout ce que le monteur « voit » et « entend ». Les images n'attendent pas les mots : elles sont lues dès que la vidéo est là, pendant l'étape 6 (`look_ahead`), en trois morceaux à la fois qui se rejoignent sur une coupe (`shot_plans._joined`). Un plan commence sur une coupe franche, ou au milieu d'un fondu (`melts` de `facemap`) : la photo ou l'écran qui apparaît par-dessus quelqu'un a donc ses propres cadres, et non les siens. |
| V1 | campagne (`edit_research`) | `campaign.py` | Qui est dans la vidéo, pour qui, ce qui a déjà percé. Une question, qui demande 3 à 6 recherches web ; si elle échoue, la même question sans le web. Une personne que ni la page ni la vidéo ne nomme n'existe pas ; un fait vient d'une page lue, de la vidéo, de sa page ou du client, sinon il ne compte pas. Les corrections du client passent devant. Une fiche vide ou inutilisable n'empêche pas les clips. |
| V2 | lecture (`edit_read`) | `scout.py`, `passages.py` | Les scènes repérées et, pendant ce temps, tous les passages qui tiennent seuls, classés par un juge à l'aveugle (`duel.py`). |
| V3 | écriture (`edit_write`) | `straight.py`, `ideas.py` | Pour chaque bonne place, des coupes simples ; pour les toutes meilleures, trois montages plus osés. Seulement des mots vraiment dits. |
| V4 | duels (`edit_fight`) | `duel.py` | Les scripts deux par deux, en cinq tours. Après le troisième, seule la meilleure moitié joue encore, puis le meilleur quart. Le juge ne lit que les paroles : ni titre, ni auteur. |
| V5 | début et voix (`edit_tell`) | `opening.py`, `cut.py`, `voice.py` | Plusieurs débuts par histoire. Le code refuse un début sans rien de fort avant la 3ᵉ seconde, une réponse donnée avant la moitié, ou plus de 5 s après elle : il s'appuie sur les passages forts et la réponse que le modèle a désignés. Si aucun début ne passe, l'histoire garde celui de son script. Un second lecteur refuse une coupe qui change le sens. |
| V6 | habillage (`edit_present`) | `headline.py`, `dress.py`, `timeline.py` | Le texte du haut, écrit en dernier et pour tous les clips à la fois ; puis images, textes et sons posés sur la voix ; puis les quatre pistes, en millisecondes. Un visage muet n'est proposé que s'il a été filmé là où le clip est dit (`Material.scenes`) : dans une vidéo qui se promène, quelqu'un filmé ailleurs n'écoute rien. Un plan ne donne à « écouter » que quelqu'un qu'on y voit, et qui a une voix dans l'épisode ou les lèvres immobiles à ce moment-là : ni un passant, ni un mur. Le texte du haut et le compteur ne tombent jamais sur un visage : chaque image du clip dit où sont les siens (`faces`, mesurés six fois par seconde par la carte des plans), et le rendu cherche la place libre la plus proche, une seule pour toute la durée du texte (`tracks/texts.py`). La bande ne passe donc pas d'un écran seul à un écran coupé en deux : le second visage arrive d'abord seul, ou elle part sur la coupe (`one_place`). Les lettres posées à même l'image (les mots de `brut`, la note jaune des trois styles) reçoivent un fin liseré noir là où l'image a déjà quelque chose d'imprimé sous elles, un pull à lettres, un écran de chiffres, une écharpe rayée : le rendu dessine les images d'abord, regarde ce qu'il y a sous chaque texte, et ne déplace rien. Aucun visage n'est coupé par le cadre d'une autre image : quand un cadre coupe le plus grand visage du premier au dernier instant, ou passe à côté, ce visage reçoit le sien, ou l'image est montrée entière sur son fond flou s'il est plus large qu'un cadre ; et une image sans visage n'est pas grossie (`_checked`). Une image figée garde le cadre de son premier instant, même si la voix change de caméra. |
| V7 | rendu (`render`) | `product.py`, `pipeline/tracks/` | Chaque version est rendue et enregistrée, la meilleure histoire d'abord. Une version qui échoue ne coûte qu'elle-même. |

**Modèles.** `CAMPAIGN_MODEL`, `EDITOR_MODEL` et `EDITOR_OPENING_MODEL` (les premières secondes) ; leurs valeurs et leurs prix sont dans `models.lock.toml`. Toutes les questions passent par `door.py`.

**Rien n'est acheté deux fois.** Mesures et réponses restent dans la mémoire de la vidéo (`job_memory.py`) : un essai interrompu reprend où il en était, avec les mêmes mots, et relit ce qu'il a déjà payé. Les histoires déjà livrées ne sont pas refaites.

**Quand un modèle ne répond pas.** Une question est reposée après 20, 60 puis 120 s. Une réponse perdue ou inutilisable coûte ce qu'elle apportait, pas la vidéo : une version, ou le texte du haut, ou l'habillage choisi (le clip part alors avec un habillage simple). Quand c'est le fournisseur qui n'a pas répondu, le journal le dit (`v4.left_out`). Un fournisseur qui ne répond plus à personne arrête l'essai (`Away`), même pendant la campagne : une panne ne fait jamais livrer des clips incomplets. Une vidéo n'est dite « sans clip » que si toutes les questions posées ont eu leur réponse.

**Ce que le client règle.** Le style des textes, par vidéo (`jobs.look` : `brut`, `etiquettes`, `surligne` ; vide = `brut`), et la fiche de la campagne (`jobs.dossier`, ses corrections dans `jobs.dossier_by_owner`). Une histoire = une ligne de `clips` = un clip décompté, quel que soit le nombre de ses versions.

**Ce qu'il faut sur la machine.** `apps/worker/scripts/build_native.sh` compile l'outil qui voit les visages et celui qui entend où tombe chaque mot. Le worker refuse de démarrer s'ils manquent ou datent d'une version précédente (`ready.py`).

**Fichiers qui restent hors du dépôt.** `EDITOR_PAIRS_FILE` (de vraies paires de clips, elles citent des vidéos d'autres personnes) et `BEATS_DIR` (des musiques sous licence). Vides, le juge décide sans exemple et les clips n'ont pas de musique : c'est l'état du lancement. Remplir `BEATS_DIR` ne suffit pas : `product.py` ne donne pas encore ces musiques au monteur.

**Ce qui n'est pas prouvé.** Le juge a trouvé le bon clip 41 fois sur 51 sur des paires réelles (16 sur 17 quand il était sûr de lui) : il aide à choisir, il ne prédit pas les vues. Le texte du haut n'a été mesuré qu'en français.

---

## Anti-hallucination : étape 10 / 8

Le LLM peut inventer des moments qui n'existent pas. **Garde-fou obligatoire avant render** :

```python
def verify_segment(transcript_words, start, end, expected_excerpt) -> bool:
    actual = " ".join(w.word for w in transcript_words if start <= w.start <= end)
    ratio = SequenceMatcher(None, actual.lower(), expected_excerpt.lower()).ratio()
    return ratio >= 0.7
```

Si un arc a un segment qui rate la vérification → l'arc complet est drop. On préfère 2 clips solides que 3 clips dont 1 hallucination.

---

## Ancrage sur le transcript (étape 9b) — la règle d'or

> **Aucune seconde émise par un LLM ne part directement dans ffmpeg.**

Mesuré le 2026-08-07 sur données réelles : **sur 7 arcs sur 8, les mots cités par
le modèle commençaient 0,7 à 8,1 s après le `start` qu'il déclarait**. Le modèle
lit le marqueur `[t]` d'une ligne de transcript comme un début, tout en citant des
mots situés plusieurs secondes plus loin dans cette ligne. Les clips ouvraient
donc sur la mise en route.

Le principe : le modèle **cite** (phrase d'ouverture, `payoff_line`), le code
**date**. Le transcript mot à mot est l'horloge de référence — gratuite, exacte,
déjà calculée.

Deux dépendances non évidentes :

1. **Les phrases ponctuées de whisper.** L'API renvoie `segments` (texte ponctué +
   bornes) en plus de `words` (sans ponctuation) : on les jetait. Récupérées via
   `timestamp_granularities=["word","segment"]` → **428 vraies phrases** contre 73
   devinées auparavant sur le même audio.
2. **La détection de silences ne marche pas sur du whisper.** Les mots reviennent
   quasi collés (écart inter-mots médian ET p90 = 0,000 s), donc un seuil en
   VALEUR s'effondre sur son plancher. Le secours utilise désormais un critère de
   RANG (les 12 % plus grands écarts), qui dégrade proprement sur n'importe quelle
   source.

Effets mesurés : dérive médiane 1,88 s → **0,12 s** (max 8,14 → 0,12), segments
correctement calés 3/7 → **7/7**, punchline à l'intérieur du clip 7/8 → **8/8**,
et les arcs sous le plancher de 12 s sont **réparés** (fin poussée à la prochaine
fin de phrase) au lieu d'être jetés en silence.

Corollaire pour le choix des modèles : un modèle incapable de dater un événement
reste utilisable pour la video-map et la deep vision, puisque **ces timecodes-là
viennent des frames qu'on extrait nous-mêmes**. Voir `docs/model-landscape.md`.

---

## Vision globale (étape 8 story) — règle d'or

> **NE JAMAIS** envoyer toutes les frames à un seul appel LLM.

On bat avant d'envoyer :

- frames chunkées en batches de 20-30 par appel
- chaque appel reçoit le transcript résumé + la fenêtre temporelle des frames
- réponses concaténées en post-traitement
- coût cible : **< 5 cents par job sur 30 min de vidéo**

Provider : OpenRouter, modèle `stages.vision_cheap` du lock (surcharge `VISION_CHEAP_MODEL`) ; le budget de raisonnement de chaque modèle est réglé dans `models.lock.toml` (`reasoning_max_tokens`) — sans ça le raisonnement consomme le budget tokens et tronque le JSON. Repli Claude Haiku configuré mais désactivé en prod (`ENABLE_FALLBACK=false`).

---

## Continuity entre segments éloignés (montage-v2, 2026-07-08)

Le montage multi-segments est le concept central : 1 à 3 moments distants
assemblés quand ils forment un vrai fil narratif (`link_reason` obligatoire
dans la réponse LLM pour tout arc multi-segments).

Au rendu, chaque **joint** entre deux segments adjacents est classé par
`score.joint_compatibility(vision_a, vision_b)` à partir de la deep vision
par segment :

- `continuous` (même décor, même présence personne) → **cut sec** ;
- `scene_change` (décors différents, ou vision manquante) → **dip-to-white
  0,10 s** de part et d'autre du joint (3 images en fondu vers le blanc à la
  fin du plan sortant, 3 depuis le blanc au début de l'entrant, cuites plan
  par plan dans le graphe EDL : aucune image retirée, durée inchangée). La
  "téléportation" devient une transition intentionnelle.

Audio au joint (21/12/2026) : chaque côté fond sur le silence qui lui
appartient (40 ms quand il existe) ; un côté qui commence ou finit sur la
parole garde une rampe anti-clic de 8 ms pour ne jamais atténuer un mot
retenu. Plus de crossfade qui raccourcit l'audio.

Le même classement alimente la pénalité de continuité du scoring (-3 par
joint continu, -8 par changement de scène, -6 si vision absente) — plus
d'écrasement forfaitaire des montages.

Le **cadrage est décidé par segment** (plus par clip) : plan visage →
crop 9:16 plein cadre centré sur `face_center_x` (renvoyé par la deep
vision) ; plan écran/slide → fit+blur letterbox. Les captions portent une
MarginV par événement selon le segment (400 plein cadre, 620 fit+blur) et
les groupes karaoké sont coupés aux joints. La garde anti-frames-noires
(blackdetect) s'applique au début de chaque segment.

---

## Améliorations qualité du rendu (implémentées 2026-06)

Livré sur `main` (merge `draft/parallel-workers`). Roadmap complète : `docs/pipeline-improvements.md`. Aucune de ces briques n'ajoute de coût LLM/vision (elles réutilisent les word timestamps et la deep vision déjà calculés).

| Brique | Où (code) | Effet |
| --- | --- | --- |
| Snapping des bords de segment | `pipeline/boundaries.py` (`snap_arc_segments`), appelé après `verify_arcs` (`current_step = snap_segments`, les 2 chemins) | cale `start`/`end` sur silence / fin de phrase via word timestamps → plus de coupe en plein mot |
| Loudnorm -14 LUFS | `pipeline/ffmpeg.py` (deux passes depuis le 21/12/2026 : mesure du dialogue monté, puis gain linéaire vers -14 LUFS / -1 dBTP ; repli une passe enregistré dans le manifeste) | volume constant entre clips |
| Gate QC post-rendu | `runner.py` (`render_qc_failed`) + `ffmpeg.py` (`volumedetect`) | rejette un clip muet / cassé / hors tolérance de durée avant l'upload |
| Sous-titres karaoké | `pipeline/captions.py` (1 event par mot, override couleur `\c` + scale) | mot prononcé surligné en temps réel |
| Persist `why` par segment | `runner.py` (`_segments_to_jsonb`) + `score.py` | la justification LLM de chaque segment est stockée (explicabilité) |

Livré ensuite (passe qualité 2026-07-06 → 2026-07-08, commits `7463048`/`5255a96`) :

| Brique | Où (code) | Effet |
| --- | --- | --- |
| Recadrage face-aware par segment | `ffmpeg.py` (`_vertical_face_crop_vf`), `prompts.py`/`vision.py` (`face_center_x`) | visage plein cadre (~50 % de hauteur) sur les plans visage, fit+blur réservé aux écrans |
| Mots coupés par l'ASR | `transcribe.py` (`merge_french_elisions`) | "J","ai" → "J'ai" (U+2019), "peut","-être" → "peut-être", "C","'est","-à","-dire" → "C'est-à-dire", "70","%" → "70%" partout (captions, excerpts, prompts) ; jamais les suites de nombres ("10","-12") |
| Signes seuls | `transcribe.py` (`attach_lone_signs`) | "?", "»", "%" ou le "000" de "10 000", que l'ASR horodate comme des mots, rejoignent leur mot ("où ?", "« Viens »,", "10 000") : plus aucun sous-titre ni aucun clip ne s'ouvre dessus. Texte et horloge inchangés |
| Captions style Submagic | `captions.py` | MAJUSCULES, 2-3 mots/groupe coupés sur pauses et joints, wrap `\N` + shrink `\fs` anti-débordement, highlight vert #00E676 jamais sur mots-outils |
| Snap frontières v2 | `boundaries.py` | frontières de phrase par les segments ASR, puis repli sur les plus grands silences (rang, pas seuil) ; extension avant jusqu'à +8 s pour finir la phrase. Si les deux ancres citées sont résolues, le snap est sauté (cause des fins suspendues, voir la méthode éditoriale) |
| Garde anti-noir | `ffmpeg.py` (`detect_black_open_for_segments`) + `runner.py` | plus d'ouverture de segment sur des frames noires |
| Transitions par joint | `runner._transitions_for_candidate`, `score.py` (`joint_compatibility`), `edl_render.py` (`white_dip`) | dip-to-white 0,10 s sur changement de scène, cut sec sinon (rebranché le 21/12/2026 : le rendu EDL faisait des cuts secs partout) |
| Cache source | `ffmpeg.py` (`yt_dlp_download`) | re-runs idempotents, plus de re-téléchargement YouTube (403 sur répétition) |

Encore en roadmap (non implémenté) : cadrage par scène À L'INTÉRIEUR d'un segment (un segment mixte visage+écran garde un seul mode), suivi du visage sur les gestes (crop statique), courbe d'énergie audio, trim des silences, variantes de titre/hook, thumbnail, juge **bloquant** (le juge vidéo natif existe en observation : `pipeline/clip_judge.py`). La diversité MMR est implémentée (`score.rank_and_pick`). Voir `docs/pipeline-improvements.md`.

## Scoring (étape 10 simple / 12 story)

Un seul score pour les deux chemins (`score.score_arc`, poids réels de
`score.py`, vérifiés le 21/12/2026) :

```
sans heatmap « most replayed » :
total = 0.26·visual_proof + 0.20·campaign_fit + 0.18·hook_strength
      + 0.16·payoff_strength + 0.10·editing_continuity + 0.10·retention

avec heatmap : chaque poids ci-dessus × 0.88, + 0.12·audience (percentile
de la courbe de re-visionnage de CETTE vidéo)
```

Constat de l'audit : `payoff_strength` repose sur `estimated_retention`, déjà
un terme du score (double comptage) ; les auto-évaluations du modèle saturent
(91-100). Recalibrage prévu sur les notes humaines du banc golden.

- `hook_strength` : noté sur **ce qui est réellement prononcé** dans les 2,5
  premières secondes de la fenêtre (`words_in_window`), pas sur le champ
  `opening_words` que le modèle contrôle — sinon il suffit d'écrire une belle
  phrase pour échapper à la pénalité d'attaque molle. Liste des connecteurs
  interdits partagée avec le prompt (source unique).
- `campaign_fit` : 0.5 × auto-évaluation LLM (`campaign_fit` renvoyé par
  arc avec `campaign_fit_reason`) + 0.5 × match mots-clés FLOU
  (difflib ≥ 0.8 : tolère les fautes du brief, "buinesse" ≈ "business").
- `editing_continuity` : pénalité par joint selon `joint_compatibility`
  (voir section continuity), plus de multiplicateur anti-montage.
- Pénalité ×0.55 si aucune personne visible sur tout le clip.

Si `visual_score = null` (vision KO) : renormaliser le poids restant.

---

## Logging coût / marge (toutes les étapes, append-only)

Colonnes dans `jobs` (déjà créées en migration 0002 + ajouts 0003) :

| Colonne | Source |
| --- | --- |
| `duration_seconds` | étape 3 |
| `credits_charged` | étape finalize |
| `transcription_cost_cents` | étape 6 (durée × tarif) |
| `analysis_tokens` | somme tokens LLM (arcs + deep vision) |
| `vision_frames_count` | total frames envoyées en vision (cheap + deep) |
| `video_map_cost_cents` | nouveau (étape 8 story) |
| `deep_vision_cost_cents` | nouveau (étape 11 story) |
| `render_seconds` | wall time étapes 13-14 |
| `storage_bytes` | somme bytes uploadés |
| `total_cost_estimate_cents` | somme calculée |
| `failed_step` | nom de l'étape d'échec |
| `retry_count` | cumul retries |

---

## Concurrence et limites

- Starter : 1 job concurrent par user
- Worker : `WORKER_CONCURRENCY` vidéos à la fois (1 par défaut), un processus chacune
- Retry budget par étape externe : **1** (LLM, vision), **2** par requête de transcription (après 2 s puis 10 s, pannes passagères seulement) ; le monteur V4 a ses propres attentes (`v4/door.py`)
- Pipeline story sur vidéo 30 min : cible totale **< 8 minutes wall-time** (transcription dominant)
- Source téléchargée : supprimée avec le dossier de travail à la fin de chaque tentative (livrée ou échouée), sauf `KEEP_SOURCES=true` (déplacée dans `KEPT_SOURCES_DIR`)
- Clips livrés : gardés, rien ne les efface automatiquement
- Mots d'un clip livré (`CORRECTIONS_FOR`, fermé par défaut) : les passages de la source dont le clip est fait sont copiés sans réencodage sous `rushes/` et gardés 30 jours. Une correction refait le clip à partir d'eux et de sa timeline (`corrections.py`), un à la fois, sans appel à un modèle. Passé ce délai, les passages et les films remplacés sont effacés

---

## Définition de succès

ClipFactory peut rendre un clip comme :

```
02:00  → il achète une Lamborghini      (setup, 17s)
12:30  → il a un accident avec          (payoff, 27s)
─────────────────────────────────────────────────────
clip final : vertical 1080x1920, 44s, fondu blanc au joint si la scène change
            score 88, rationale = "contraste achat/accident"
```

Sans exploser la marge :

- video map cheap (< 5 cents)
- deep vision seulement top 5 arcs
- log coût détaillé par job
- 1 crédit = 1 clip livré ; une vidéo sans clip n'est pas débitée, cinq en 24 h demandent une pause
