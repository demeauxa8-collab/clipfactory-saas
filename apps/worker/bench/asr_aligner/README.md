# Banc « horloge des mots » — 21 décembre 2026

**Candidat pour le prochain test en stack complète : Cohere Transcribe 2, sans
aligneur.** Qwen introduit davantage de mots de durée nulle et n'améliore pas
globalement cette configuration. Ce banc ne choisit aucun modèle de production.

Les mesures automatiques sont terminées : 5 extraits de 5 minutes, 20 réponses
ASR réussies, 20 alignements locaux, 40 lignes de résultats. La correction à
l'écoute des références et la confirmation des hallucinations restent à faire :
aucune référence humaine n'était disponible, et la session ne supporte pas
l'entrée audio. **Aucun WER humain n'est annoncé.**

## Corpus et méthode

Deux extraits FR et un EN viennent du golden set ; deux autres FR de l'expérience
d'octobre. Les premières 300 s sont encodées en MP3 mono 16 kHz, 64 kbit/s.
Médias, chemins, noms et transcriptions restent dans `.briefs/`, hors Git.
Chaque moteur reçoit exactement les mêmes empreintes audio.

Identifiants et prix vérifiés dans le catalogue OpenRouter le jour des appels,
puis revérifiés lors de la reprise. La capture compte 41 modèles de transcription,
ce qui ne garantit pas des horodatages au mot fonctionnels.

| Moteur | ID exact | Catalogue USD/min | Mesuré USD/min |
| --- | --- | ---: | ---: |
| Whisper large v3 | `openai/whisper-large-v3` | 0,00045 | 0,00066 |
| Cohere Transcribe 2 | `cohere/transcribe-2` | 0,00150 | 0,00150 |
| Voxtral Small Transcribe 3 | `mistralai/voxtral-small-transcribe-3-0` | 0,00400 | 0,00400 |
| Parakeet TDT 0.6B v3 | `nvidia/parakeet-tdt-0.6b-v3` | 0,00100 | 0,00100 |

Parakeet est le quatrième candidat : le catalogue annonce des mots horodatés,
le modèle vise plusieurs langues européennes et son prix permet de tester tout
le corpus sous le plafond. Sa sortie réelle décide ensuite de son admissibilité.
Sources : [catalogue](https://openrouter.ai/api/v1/models?output_modalities=transcription),
[capacités Whisper](https://openrouter.ai/api/v1/audio/transcriptions/models/openai/whisper-large-v3),
[Cohere](https://openrouter.ai/api/v1/audio/transcriptions/models/cohere/transcribe-2),
[Voxtral](https://openrouter.ai/api/v1/audio/transcriptions/models/mistralai/voxtral-small-transcribe-3-0),
[Parakeet](https://openrouter.ai/api/v1/audio/transcriptions/models/nvidia/parakeet-tdt-0.6b-v3).

Les appels `POST /api/v1/audio/transcriptions` utilisent l'audio base64,
`verbose_json` et `language=fr` ou `en` explicitement transmis. Whisper, Cohere
et Parakeet reçoivent `timestamp_granularities=["word","segment"]`. Voxtral refuse
`word` avec HTTP 400 malgré son catalogue : le rejet est conservé, puis ses cinq
appels réussis demandent seulement `segment`. Aucun retry automatique.

Aligneur : [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B),
licence Apache-2.0 vérifiée, révision
`c7cbfc2048c462b0d63a45797104fc9db3ad62b7`. Modèle et processeur utilisent le même
snapshot local. CPU, float32, SDPA, quatre threads ; Metal est indisponible dans
ce bac à sable. Fenêtres issues des horloges natives, cible de 24 s et marges de
0,6 s ; une unité segment peut dépasser la cible. Une horloge native hors audio
déclenche un alignement du texte complet sur 300 s, limite de cinq minutes
annoncée sur la fiche. Le repli est tracé, les horloges natives restent intactes.

## Résultats des horloges

Aucune réparation ni suppression avant mesure. Écart nul :
`abs(next.start - previous.end) <= 1e-6 s` ; durée nulle : `end - start <= 1e-6 s`.
Taux calculés par somme des numérateurs/dénominateurs, sans moyenne des taux.
Le contrôle des dépassements audio tolère 50 ms de bord. « — » signifie absence
d'horloge au mot, jamais un taux de défaut nul.

| Moteur | Horloge | Mots | Écarts nuls | Mots de durée nulle | Mots ponctués | Latence moyenne / extrait |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Whisper | native | 5 512 | 79,17 % | 68 / 1,23 % | 12,0 % | 5,14 s |
| Whisper | + Qwen | 5 478 | 82,93 % | 667 / 12,18 % | 0 % | 28,24 s |
| Cohere | native | 5 564 | 82,39 % | **0 / 0 %** | **18,5 %** | **1,83 s** |
| Cohere | + Qwen | 5 564 | 83,74 % | 521 / 9,36 % | 0 % | 25,41 s |
| Voxtral | native | — | — | — | — | 12,49 s |
| Voxtral | + Qwen | 6 175 | 84,08 % | 1 520 / 24,62 % | 0 % | 37,88 s |
| Parakeet | native | 4 701 | 72,15 % | 34 / 0,72 % | 13,3 % | 2,51 s |
| Parakeet | + Qwen | 4 691 | 79,04 % | 718 / 15,31 % | 0 % | 25,41 s |

La latence inclut l'API et l'alignement, hors chargement local (0,89–3,28 s).
L'alignement ajoute en moyenne 22,90–25,39 s par extrait selon le moteur, sans
appel payant. Un écart nul peut aussi correspondre à une parole continue : ce
chiffre seul ne prouve pas une mauvaise coupe. Les 79,17 % de Whisper concernent
un autre corpus que les 83,5 % de l'audit initial.

Les horloges natives au mot ne présentent ni chevauchement ni ordre inversé.
Après Qwen, les chevauchements sont 42/43/18/35 et les débuts inversés 36/33/11/29
pour Whisper/Cohere/Voxtral/Parakeet. Les fenêtres avec marges sont traitées
indépendamment : leur jonction n'est pas réconciliée. Ces défauts sont mesurés.

Le processeur Qwen retire la ponctuation et soude parfois des éléments contenant
un trait d'union ou une virgule. Le texte complet est conservé dans l'artefact,
mais pas sa ponctuation dans les mots alignés. Les tokens normalisés changent sur
2/5 extraits Whisper, 4/5 Cohere, 5/5 Voxtral, 5/5 Parakeet. Une intégration future
devrait préserver les unités et la ponctuation du transcript, puis être remesurée.

## Attaques audio : mêmes mots avant/après

Échantillon de **200 mots, 40 par extrait**, sans remise, graine
`20261221 + index de l'extrait`. Le medoid du vote fournit la base lexicale ; si
son horloge est au segment, une horloge native au mot sert de base. Seules les
unités lexicales exactement concordantes sont rapprochées : aucune interpolation
pour une élision scindée ou un mot absent.

Dans ce corpus, cette règle choisit **Cohere comme base dans les cinq extraits** :
le tirage favorise donc sa tokenisation. Ce biais empêche de traiter le tableau
d'énergie comme une preuve indépendante de sa supériorité.

L'ancre est la médiane d'au moins deux horloges natives, séparées d'au plus
400 ms. Qwen ne définit jamais sa propre cible. Dans ±400 ms : trames RMS de
5 ms, montée après 20 ms faibles et avant 20 ms fortes ; seuil au percentile 15
plus 20 % de l'écart jusqu'au percentile 90, contraste minimal de 2,5.

**165/200 montées identifiables** : 38/28/37/26/36 selon les cinq extraits.
35 absences : 15 sans deux moteurs concordants, 10 avec ancrages trop éloignés,
6 sans montée isolée, 4 sans contraste. Elles ne deviennent jamais zéro erreur.

**Indicateur d'énergie, pas vérité phonétique ni précision validée sur 200 attaques
réelles.** Une syllabe voisine, la musique et le choix de la base peuvent biaiser
la mesure ; l'ancre native peut favoriser les moteurs qui la constituent. Pas
de comparaison directe aux précisions publiées sur d'autres jeux de données.

| Moteur | Mots communs native/Qwen | Erreur absolue moyenne native | Avec Qwen |
| --- | ---: | ---: | ---: |
| Whisper | 146 | 133,5 ms | 135,3 ms |
| Cohere | 164 | **110,9 ms** | 128,1 ms |
| Parakeet | 132 | 118,5 ms | 239,8 ms |
| Voxtral | 0 | — | aucune paire native |

Whisper + Qwen améliore néanmoins sa médiane absolue (110,0 → 85,0 ms) et son P90
(285,0 → 243,0 ms), sans améliorer sa moyenne. Voxtral aligné : 159 mots mesurés,
moyenne 1 463,3 ms, dominée par l'extrait EN défaillant. Des sous-ensembles différents
ne constituent pas une comparaison appariée.

## Texte et références

Vote sur les **120 premières secondes** de chaque extrait : medoid par distance
d'édition, alignement des tokens, insertions/suppressions incluses. Les égalités
sont départagées par ordre stable et signalées sans majorité stricte. Total :
2 209 tokens, 602 désaccords, dont 107 sans majorité stricte. Voxtral utilise Qwen
pour isoler la fenêtre faute de mots natifs : limite supplémentaire de cette
référence provisoire. **0/5 références corrigées à l'écoute.**

Normalisation : Unicode NFC, casse/ponctuation ignorées, élisions scindées en
tokens ; accents, nombres et hésitations conservés sans expansion. Levenshtein
compte insertions, suppressions et substitutions. Le WER lexical est identique
avant/après aligneur par construction : il porte sur le texte du moteur, tandis
que les changements de tokenisation de Qwen sont suivis séparément.

| Moteur | Erreurs / tokens du vote | Désaccord avec vote, **pas WER humain** | Marques .!?… / min |
| --- | ---: | ---: | ---: |
| Whisper | 193 / 2 209 | 8,74 % | 14,16 |
| Cohere | 133 / 2 209 | 6,02 % | 18,84 |
| Voxtral | 122 / 2 209 | 5,52 % | 22,16 |
| Parakeet | 371 / 2 209 | 16,79 % | 13,32 |

Le vote contient les moteurs qu'il évalue : biais circulaire, aucune supériorité
lexicale humaine démontrée. Deux bonnes minutes ne garantissent pas la suite.
Le compteur de ponctuation repère des groupes de marques, pas des frontières de
phrases validées ; décimales, abréviations et hésitations peuvent le gonfler.

Sur les quatre extraits FR, élisions jointes / paires potentiellement scindées :
Whisper **96 / 241**, Cohere **352 / 0**, Parakeet **220 / 1**, Voxtral aligné
**359 / 0** (aucun mot natif). Le repérage des scissions reste heuristique.

Hallucinations : diagnostics sur les 10 premières/dernières secondes, seuil
réglable de -50 dBFS, sans suppression. L'énergie ne prouve pas qu'un mot a été
prononcé. Une page privée prépare les écoutes et leurs notes. **Aucun taux
d'hallucination validé**, faute d'écoute humaine attestée.

## Recommandation

- **Cohere natif à comparer à la baseline en stack complète** : zéro mot de durée
  nulle, ponctuation exploitable, élisions généralement jointes, latence faible.
  Juger les clips à l'aveugle sur une version figée du pipeline, selon le plan du
  projet. Ce banc d'étape ne justifie aucun changement du lock.
- **Qwen avec ce découpage non retenu comme défaut** : davantage de durées nulles,
  jonctions désordonnées, ponctuation perdue et aucun gain global sur les paires.
  Cela évalue ce montage CPU et cette segmentation, pas toutes les possibilités
  du modèle ni toutes ses configurations.
- **Voxtral natif éliminé pour les coupes via cette route OpenRouter** : `word`
  refusé. Sur EN, 75/166 segments dépassent 300 s, jusqu'à **570 s** ; le texte
  comporte des répétitions. Qwen donne 1 102/1 789 mots EN de durée nulle.
- **Parakeet non retenu pour la stack FR** : passages rendus en anglais dans deux
  sources FR malgré `language=fr`. Moins d'écarts nuls ne compense pas ce défaut.
  L'échantillon EN seul ne suffit pas à le sélectionner.
- **Whisper reste la baseline** : 68 mots de durée nulle et élisions souvent
  scindées. Aucun fichier ni modèle de production n'est modifié.

## Coût et reprise sûre

`usage.cost` : Whisper 0,01650 USD, Cohere 0,03750 USD, Voxtral 0,10000005 USD,
Parakeet 0,02500005 USD ; total **0,17900010 USD**. Un appel Whisper a coûté
0,00750 USD plutôt que 0,00225 USD attendus : les annonces ne remplacent pas la
facture. Le HTTP 400 sans coût garde **toute** sa réserve de 0,0800000400 USD.
Total prudent : **0,2590001400 USD / 1 USD**, aucun appel en attente. Il ne s'agit
pas de la dépense globale de la clé partagée. Aucun appel de transcription
supplémentaire pendant la reprise.

Registre verrouillé, réservation avant envoi de quatre fois le tarif catalogue,
durée arrondie à la minute supérieure. Coût manquant, timeout ou erreur incertaine
bloquent les appels. Un refus explicite de `word` peut conserver sa réserve pour
un essai paramétré autrement. Aucun rejeu d'appel réglé, même avec l'ancien format
d'identité. Catalogue du jour UTC exigé. Un dépassement de réservation arrête les
appels suivants ; la marge n'est pas un plafond garanti par le fournisseur.

## Reproduire dans un clone de test

Prévoir FFmpeg et Python 3.12. Pour un nouvel environnement :

```bash
export PATH=/opt/homebrew/bin:$PATH
export UV_CACHE_DIR="$PWD/.briefs/cache/uv"
export PIP_CACHE_DIR="$PWD/.briefs/cache/pip"
export HF_HOME="$PWD/.briefs/cache/huggingface"
export TOKENIZERS_PARALLELISM=false
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r apps/worker/bench/asr_aligner/requirements.txt
cp apps/worker/bench/asr_aligner/plan.example.json .briefs/plan.json
```

Adapter le plan à 3–5 fichiers privés. Injecter la clé dans `OPENROUTER_API_KEY`
uniquement pour `transcribe` ; aucun `.env` n'est lu par les scripts. Nouveau
dossier de sortie pour une nouvelle expérience ; dossier existant pour reprendre
les résultats, sans effacer le registre. Depuis la racine du clone :

```bash
.venv/bin/python apps/worker/bench/asr_aligner/bench.py prepare --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/bench.py catalog --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/bench.py transcribe --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/bench.py align --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/verify.py --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/bench.py measure --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/bench.py review --plan .briefs/plan.json
.venv/bin/python apps/worker/bench/asr_aligner/summarize.py --output .briefs --destination .briefs/summary.json
.venv/bin/python -m pytest apps/worker/bench/asr_aligner/tests -q
```

Avec le modèle déjà téléchargé, `HF_HUB_OFFLINE=1` évite tout contact Hugging Face.
Les caches doivent conserver texte, fenêtres, modèle, révision, appareil et
précision identiques, sinon arrêt. `verify.py` contrôle les empreintes, le MP3
mono 16 kHz, toutes les cellules source/moteur, les horloges, la langue demandée
et les coûts. `requirements.txt` fige les versions principales testées.

Ouvrir `.briefs/review/index.html`, corriger réellement 0–120 s de chaque extrait,
écouter les deux bords et exporter les JSON. Ranger les exports dans
`.briefs/references/<source>/reviewed.json` et relancer `measure`, puis `summarize`.
La page ne fait aucune requête réseau. Statut, auteur, texte, fenêtre et empreinte
audio de chaque référence sont vérifiés.

Sorties privées : `manifest.json`, `catalog/`, `cost_ledger.json`, `raw/`,
`aligned/`, `references/`, `review/`, `results.json`, `onset_sample.json`,
`summary.json`, `verification.json`, `runtime.json`, `reproducibility.json`.
Aucun média ni transcript dans Git. Aucun service, aucune base, aucun endpoint
produit ni fichier du worker de production ne change.
