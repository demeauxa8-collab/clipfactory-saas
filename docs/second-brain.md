# Second cerveau de montage : architecture, boucle d'apprentissage et plan

> Rédigé le 21/12/2026. Complète [`docs/playbooks.md`](playbooks.md), qui décrit les types un par un. Statut : proposition ; seuls les playbooks (données, validateur, tests) existent dans ce dépôt, et **rien n'est encore branché au runner**. Les chiffres viennent de nos audits internes, de la bibliothèque privée de clips (agrégats seulement) et de pages publiques lues le 21/12/2026 ; leurs sources sont dans `playbooks/references.yaml` et `playbooks/library-stats.yaml`.

## 0. En une page

**Ce que c'est.** Un petit ensemble de données versionnées, consultées à des points fixes du pipeline :

1. les **playbooks** par type de campagne (ce dépôt) ;
2. les **exemples annotés** (la bibliothèque privée de clips) ;
3. les **notes à l'aveugle du fondateur** ;
4. les **décisions des clients** (les téléchargements) ;
5. les **votes** (bon ou mauvais clip, avec une raison) ;
6. plus tard, les **vues réelles**.

**Ce que ce n'est pas.** Ni une base de connaissances qu'un agent parcourt, ni un « directeur » qui monte librement, ni un prédicteur de viralité.

**Le constat qui commande tout le reste.** Ce qui manque n'est pas du savoir, c'est de la **mesure** :

- zéro note humaine n'existe ;
- la seule mesure de qualité vient d'un juge automatique, sur 18 clips ;
- sur ces clips, **la méthode a compté plus que le modèle** : 2 clips publiables sur 6 pour la méthode produit, 4 sur 6 pour la méthode éditoriale, avec des modèles 4,5 fois moins chers comme avec les plus chers.

Le second cerveau commence donc par trois choses : des règles écrites et sourcées (les playbooks), des étiquettes humaines, et un banc qui dit si une règle améliore les clips.

**Les décisions à prendre (Augustin).**

1. Noter 40 clips à l'aveugle, en 2 à 3 h.
2. Valider la migration du brief (`campaigns.playbook_id`, `campaigns.brief`).
3. Choisir les vidéos du banc par type, qui restent ensuite privées.
4. Décider de l'ordre de lancement proposé au §8.

## 1. Pourquoi la tentative de septembre a échoué

La branche d'archive `codex/full-stack-benchmark-2026-09-12` contenait un « Director 2.2 » et un « second brain » (coffre de notes, recherche de campagne, autorités de signature, gouvernance de l'apprentissage) : environ 20 000 lignes, jamais branchées au runner. Ses propres rapports disent pourquoi elle n'a rien livré :

- **Elle construisait la confiance dans des données qui n'existaient pas.** Environ 65 % des quelque 18 700 lignes inventoriées servaient à signer, gouverner et promouvoir des résultats ; aucun résultat réel n'a jamais existé.
- **Elle ne lisait pas la seule donnée utile.** Les retours clients bon/mauvais sont écrits en base depuis le début et n'ont jamais été lus par le worker.
- **Le Director libre a échoué** avant qu'on lui impose un contrat précis. Une fois contraint, il a réparé les fins de trois clips d'une seule vidéo, mais a perdu la promesse du titre en raccourcissant.
- **La sécurité bloquait le produit.** Faute d'« autorité vision signée », les rendus gardaient de grandes bandes noires, alors que tout tournait dans le même processus.
- **Rien n'était mesuré.** Une vidéo, trois clips, aucune revue à l'aveugle, aucune vue. La recherche de campagne a produit une source exploitable sur quatre.

La leçon tient en trois règles. Mesurer avant de construire. Des données avant de l'infrastructure. Un seul changement à la fois, jugé sur les clips produits.

## 2. Les données : inventaire honnête

| Donnée | Où elle vit | Volume au 21/12/2026 | Qui l'écrit | Public ou privé | Utilisable quand |
|---|---|---|---|---|---|
| Playbooks | `playbooks/*.yaml` (ce dépôt) | 10 brouillons, 0 relu | agents, puis Augustin | public | dès maintenant, comme a priori |
| Exemples annotés | bibliothèque privée de clips | 157 clips, 6 vidéos sources connues, 18 verdicts de juge, **0 note humaine** | catalogage automatique | privé, agrégats seulement | comme contre-exemples (fins coupées) et repères de durée de ce que nous produisons, pas comme « bons » exemples |
| Notes à l'aveugle | page de notation du banc B0 (export `ratings.csv`) | **0 conservée** (les notes de la comparaison A/B/C sont restées dans un navigateur) | Augustin | privé | après 40 clips notés : seuil du juge, poids, rendement de départ |
| Décisions des clients | événement `clip_download` (table `analytics_events`) | non compté ici | l'application | privé | signal faible de « gardé », à partir de quelques centaines de téléchargements |
| Votes | table `campaign_feedback` (bon/mauvais, note de 500 caractères, un vote par clip et par personne) | écrit, **jamais lu** ; l'interface n'envoie pas la note | les clients | privé | avec des raisons fermées (`playbooks/reasons.yaml`), dès 5 votes par campagne |
| Vues réelles | rien | — | les clients, par lien ou export | privé | proposition : table `clip_performance`, à partir de 30 publications par compte |
| Références externes | échantillon privé d'une agence (8 publications d'un compte) | 1 gagnant sur 5 versions d'une publication | — | privé, agrégats seulement | comme indice de format, jamais comme mesure de nos clips |

Deux remarques comptent pour la suite.

- **Les 157 clips de la bibliothèque décrivent ce que nous produisons, pas ce qui marche.** Leurs durées (médiane de 21 s sur les sources infopreneur) reflètent un prompt qui demandait 12 à 25 s.
- **Le juge automatique n'est pas une vérité.** Il ne s'accorde avec la métrique automatique de fin de phrase que sur 14 clips sur 18. Son seuil de 80 rejetait des clips qu'il disait lui-même publiables. Seules des notes humaines trancheront.

## 3. Où chaque donnée est consultée dans le pipeline

Le pipeline visé est celui de la méthode éditoriale (sélection par identifiants de phrases ponctuées, audit, vérification audio, juge qui filtre), portée dans le runner derrière un drapeau, comme le prévoit l'audit de la méthode. Les playbooks s'y lisent à ces points précis :

| Étape | Ce qu'elle lit | Effet | Aujourd'hui |
|---|---|---|---|
| Création de la campagne | `brief-base.yaml`, `brief` et `routing` du type | formulaire par type, type proposé, valeurs par défaut | 7 champs libres, pas de type |
| Transcription | `language` ; noms et termes du brief (intervenants, outil, jeu) | langue fixée, termes justes dans les sous-titres | langue déclarée par YouTube quand elle existe (depuis le 21/12/2026) ; sans elle, un cas de traduction du français vers l'anglais avait été observé en laboratoire |
| Sélection | bloc playbook : définition, critères et poids comme priorités, exclusions, durées (la durée du brief prime), structures, formules d'ouverture, règles d'ouverture et de fin ; puis, quand ils existent, 2 bons et 2 mauvais exemples de la campagne | les candidats suivent les règles du type | prompt unique pour tous les types |
| Contrôles déterministes | durées, phrase terminale, phrases d'ouverture refusées, textes obligatoires | refus avant tout appel payant | bornes 12-60 s ; le recalage sur fin de phrase est sauté quand les citations sont résolues |
| Audit éditorial | critères comme grille de notation, exclusions, politique de chiffres, promesse autorisée | tri des candidats, raisons écrites | n'existe pas en production |
| Cadrage et rendu | `edit_preset` : mise en page, thème de sous-titres, titre écrit ancré, effets dans leurs limites, transitions ; plateformes (zones sûres) ; mention publicitaire | le montage du type | source en 1080p, visage verrouillé ou `fit_blur`, `standard_karaoke` (aucun ajout sur une source déjà sous-titrée), coupe sèche ou fondu blanc quand la scène change, aucun effet, aucun titre écrit |
| Juge | contrôles du type et contrôles communs, raisons fermées, seuil du type quand il est calibré | filtre et réparation de fin avant rejet | désactivé par défaut ; une fois activé, il observe et son verdict est gardé avec le clip, sans rien bloquer |
| Livraison | textes obligatoires de la légende, rappel de la mention publicitaire, raisons du choix | légende prête à coller, rapport client | aucune légende proposée ; les raisons du choix sont stockées avec chaque clip depuis le 21/12/2026 |
| Retours | raisons fermées (`reasons.yaml`) pour les votes et la notation | des votes comparables aux verdicts du juge | bon/mauvais sans raison |

Trois règles d'injection :

1. **Le playbook n'écrase jamais le brief.** Une règle écrite par le client (durée, sujet à éviter) prime sur la valeur par défaut du type.
2. **Le playbook est du texte de confiance, le brief non.** Le playbook entre dans la partie système du prompt. Le brief reste entre les balises « BEGIN BRIEF » existantes, traité comme des données, après `sanitize_campaign`.
3. **Le pipeline ne lit que des valeurs fermées.** Le modèle choisit un thème, un mode de cadrage, un effet dans une liste ; il n'écrit jamais un nombre de secondes ni une commande de rendu. C'est déjà la règle du moteur EDL.

## 4. La boucle d'apprentissage et sa mesure

### 4.1 Ce qu'on mesure

- **Critère principal : le rendement publiable**, c'est-à-dire la part des clips qu'Augustin juge publiables tels quels, à l'aveugle, sur la page de notation B0, avec les raisons fermées.
- **Critères secondaires**, automatiques et gratuits :
  - fins suspendues ;
  - ouvertures dépendantes ;
  - coupes dans un mot ;
  - part des durées dans la fourchette du type ;
  - coût par clip et temps de traitement.
- **Plus tard**, les vues réelles, rapportées à la médiane du compte qui publie. L'effet du compte écrase tout le reste ; des vues brutes ne disent rien.

### 4.2 Le protocole par type

1. **Figer le banc du type** : 3 à 5 vidéos publiques (§4.5), un brief de test par vidéo, des sources téléchargées une fois et vérifiées par empreinte, comme le banc B0. La liste figée, les briefs, les clips et les notes restent hors du dépôt.
2. **Mesurer l'existant** : 5 clips par source, soit 15 à 25 par type, notés à l'aveugle avec leurs raisons.
3. **Changer une seule chose** (une règle, un poids, une durée, un bloc de montage), relancer, noter à l'aveugle les deux versions mélangées.
4. **Décider** : on garde si le rendement gagne au moins 10 points sur au moins 40 clips cumulés du type, sans hausse d'une raison fatale. Sinon on rejette et on garde la donnée.
5. **Le juge ne devient un filtre** qu'avec un accord κ ≥ 0,6 et un rappel ≥ 0,8 sur les rejets humains, mesurés par type : le seuil de 80 calibré sur un modèle plus fort ne vaut pas pour un autre.

Les petits échantillons trompent. Sur 6 clips, l'intervalle de confiance à 95 % d'un taux fait environ ±40 points ; sur 20 clips ±22 points ; sur 40 clips ±15 points. Aucune conclusion par type avant 40 clips notés.

### 4.3 Ce que le système apprend, selon le volume de données

| Volume | Ce qui change | Comment on vérifie |
|---|---|---|
| 0 étiquette (aujourd'hui) | les playbooks servent d'a priori ; les poids sont des priorités dans le prompt et la grille d'audit | banc golden du type |
| 5 votes ou plus sur une campagne | 2 bons et 2 mauvais clips de la campagne, avec leurs raisons, en exemples contrastés dans la sélection et dans le juge | le suivi de préférences par simple prompt est fragile : on le mesure sur le banc avant de l'activer |
| 40 notes humaines ou plus sur un type | seuil du juge recalibré pour ce type ; poids ajustés aux critères qui séparent réellement les clips gardés des clips refusés | accord juge-humain, rendement avant/après |
| 30 publications avec vues ou plus par compte | des a priori de performance par compte (durée, formule d'accroche), en écart à la médiane du compte, bornés et expliqués à l'utilisateur | test A/B de publication sur le même compte |
| Bien au-delà | exploration contrôlée d'une partie des clips | seulement si les étapes précédentes ont prouvé un effet |

### 4.4 Les tests à mener en premier

- **Titre écrit, avec ou sans**, sur l'infopreneur et le développement personnel.
  - Pourquoi : c'est la différence la plus nette de l'échantillon d'agence, une recommandation des références du fondateur, et une forme de « texte original » qu'Instagram compte comme un apport.
  - Comment : à l'aveugle sur le banc, puis en publication réelle sur un même compte partenaire.
- **20 s contre 35 s** sur l'infopreneur. Le juge préfère les extraits longs ; les publications de l'agence sont courtes, mais ce sont des montages.
- **Montage d'histoire contre extrait continu**, quand la source contient l'histoire entière : deux à trois segments éloignés, avec une carte écrite de saut dans le temps.

### 4.5 Le banc golden par type : vidéos publiques proposées

Les URL viennent des playbooks ; titres et chaînes ont été vérifiés le 21/12/2026. Aucune n'a de lien connu avec un client ou un prospect : le validateur le vérifie contre la liste privée. La spec B0 veut que la liste golden reste hors du dépôt. Ces URL sont donc des **candidates publiques**, sans brief ni identifiant de la bibliothèque. La liste figée, avec ses briefs, ses clips et ses notes, reste privée ; si Augustin préfère ne rien publier, on retire ce tableau et les blocs `golden_bench`.

<!-- BEGIN GENERATED: golden bench (python playbooks/render_docs.py) -->

| Type | Vidéo publique proposée | Langue | Rôle dans le banc | Risque de droits | Ce qu'elle teste |
|---|---|---|---|---|---|
| `infopreneur_business` | [Olivier Roland](https://www.youtube.com/watch?v=q2Tz8rYecYs) | fr | cas nominal | faible | Créateur business seul face caméra, en français (format vu sur la miniature seulement). |
| `infopreneur_business` | [Olivier Roland](https://www.youtube.com/watch?v=3N8Xx4xpbTo) | fr | cas nominal | faible | Récit et leçon : teste la structure épreuve puis preuve. |
| `infopreneur_business` | [Alex Hormozi](https://www.youtube.com/watch?v=tHSsOquoU5U) | en | cas nominal | faible | Business en anglais, seul, avec graphiques à l'écran : teste le choix entre visage et preuve. |
| `infopreneur_business` | [Alex Hormozi](https://www.youtube.com/watch?v=oUmxbNB6BH0) | en | cas difficile | faible | Maximes très denses et chiffres : teste la politique de chiffres et les fins de phrase. |
| `personal_development` | [David Laroche FR](https://www.youtube.com/watch?v=vYDkzFdcSsY) | fr | cas nominal | faible | Conseils en liste, face caméra, en français. |
| `personal_development` | [David Laroche FR](https://www.youtube.com/watch?v=Q-bEvMfgH0k) | fr | cas difficile | faible | Sujet proche de la santé mentale : teste la limite de santé et les prescriptions hors contexte. |
| `personal_development` | [Mark Manson](https://www.youtube.com/watch?v=rHyFrkaWspY) | en | cas nominal | faible | Leçons de vie en anglais, seul face caméra. |
| `personal_development` | [Mark Manson](https://www.youtube.com/watch?v=8o4FwiST_Uo) | en | cas difficile | faible | Psychologie vulgarisée : teste les affirmations générales et la fidélité des nuances. |
| `podcast_interview` | [LEGEND](https://www.youtube.com/watch?v=Bsnf52K8Kg4) | fr | cas nominal | faible | Podcast français en studio, déjà monté en multi-caméra : teste le recadrage plan par plan. |
| `podcast_interview` | [HugoDécrypte - Grands formats](https://www.youtube.com/watch?v=mibOt0yt5Hk) | fr | cas nominal | faible | Entretien français avec humour et rires partagés : teste les ruptures de ton. |
| `podcast_interview` | [Thinkerview](https://www.youtube.com/watch?v=DNKpou9EhaQ) | fr | cas difficile | faible | Long direct en français, intervieweur hors champ : teste la question incluse et la durée au-delà des offres. |
| `podcast_interview` | [The Diary Of A CEO](https://www.youtube.com/watch?v=pz6jhMPA-2w) | en | cas nominal | faible | Podcast business anglais en multi-caméra, chiffres d'argent à qualifier. |
| `podcast_interview` | [FLAGRANT](https://www.youtube.com/watch?v=_Jhu2gMnd0g) | en | cas difficile | moyen | Trois voix ou plus qui se chevauchent : teste le refus du brouhaha. Contenu adulte. |
| `conference_talk` | [Stanford](https://www.youtube.com/watch?v=UF8uR6Z6KLc) | en | cas nominal | moyen | Orateur seul au pupitre, trois histoires complètes : le cas nominal. |
| `conference_talk` | [Google](https://www.youtube.com/watch?v=wYSncx9zLIU) | en | cas difficile | moyen | Keynote avec diapositives, démos et vidéos intégrées : teste le refus des moments qui dépendent des diapositives. |
| `conference_talk` | [Devoxx France](https://www.youtube.com/watch?v=47BlShlc4E8) | fr | cas nominal | moyen | Exposé technique en français, orateur seul avec diapositives. |
| `conference_talk` | [Devoxx France](https://www.youtube.com/watch?v=joOgIwRivIA) | fr | cas nominal | moyen | Exposé en français devant un public : teste le rire et l'applaudissement après la chute. |
| `education_tutorial` | [Andrej Karpathy](https://www.youtube.com/watch?v=kCc8FmEb1nY) | en | cas difficile | faible | Presque uniquement du code à l'écran : teste la lisibilité du texte. |
| `education_tutorial` | [Traversy Media](https://www.youtube.com/watch?v=32M1al-Y6Ag) | en | cas nominal | faible | Terminal et code en écran partagé avec le présentateur. |
| `education_tutorial` | [Bertrand . Tech](https://www.youtube.com/watch?v=aZ-SY0ORaoA) | fr | cas nominal | faible | Logiciel en screencast, en français, étapes nettes. |
| `education_tutorial` | [Apprendre Blender](https://www.youtube.com/watch?v=Mx0Vi7UnTuY) | fr | cas difficile | faible | Interface 3D : moments visuels sans parole, ce que la parole ne voit pas. |
| `comedy_humor` | [Jamel TV](https://www.youtube.com/watch?v=AZRZib-wLNo) | fr | cas nominal | moyen | Stand-up en français avec rires du public et silences à gérer. |
| `comedy_humor` | [Jamel TV](https://www.youtube.com/watch?v=CZz50IW6hI8) | fr | cas nominal | moyen | Même format, image plus récente. |
| `comedy_humor` | [Comedy Central Stand-Up](https://www.youtube.com/watch?v=5S5iZZEtTkg) | en | cas nominal | moyen | Stand-up en anglais aux chutes nettes. |
| `comedy_humor` | [Comedy Central Stand-Up](https://www.youtube.com/watch?v=qvXva2_FlXg) | en | cas difficile | moyen | Une heure de stand-up : rappels de blagues précédentes à écarter. |
| `news_commentary` | [C dans l'air - France Télévisions](https://www.youtube.com/watch?v=EHGHamgStoU) | fr | cas difficile | élevé | Plateau à plusieurs avec habillage et extraits intégrés : teste l'attribution et les images de tiers. |
| `news_commentary` | [Mediapart](https://www.youtube.com/watch?v=4ho89tb6sic) | fr | cas nominal | moyen | Débat en studio : positions nuancées, risque de coupe qui déforme. |
| `news_commentary` | [Piers Morgan Uncensored](https://www.youtube.com/watch?v=chMBHcxNC5Q) | en | cas difficile | élevé | Commentaire et interview avec extraits d'actualité intégrés. |
| `news_commentary` | [Philip DeFranco](https://www.youtube.com/watch?v=qvuNNaxAHB8) | en | cas nominal | moyen | Commentaire face caméra avec visuels d'actualité ; sujet politique sensible. |
| `stream_gaming` | [Gotaga Replay](https://www.youtube.com/watch?v=ehB-xbbO8fo) | fr | cas nominal | moyen | Rediffusion YouTube d'un live à plusieurs voix : facecam et jeu, pics d'excitation. |
| `stream_gaming` | [Gotaga Replay](https://www.youtube.com/watch?v=9Z2nWDw9_Fk) | fr | cas nominal | moyen | Jeu social à plusieurs invités et longues manches. |
| `stream_gaming` | [Ninja](https://www.youtube.com/watch?v=OwsCtm3HMYc) | en | cas nominal | moyen | Live en anglais, facecam et jeu, plusieurs invités. |
| `stream_gaming` | [Ponce Replay](https://www.youtube.com/watch?v=auQtPDVbumw) | fr | cas difficile | moyen | Discussion à beaucoup de voix, avec ou sans écran de jeu : cas où la parole domine. |
| `lifestyle_vlog` | [Mcfly et Carlito](https://www.youtube.com/watch?v=KZPXZ90uYiw) | fr | cas nominal | faible | Voyage à deux, plusieurs lieux, beaucoup de moments non parlés. |
| `lifestyle_vlog` | [SQUEEZIE](https://www.youtube.com/watch?v=ZLZcox7Pae4) | fr | cas difficile | faible | Vlog produit au montage rapide avec images d'illustration. |
| `lifestyle_vlog` | [Amixem](https://www.youtube.com/watch?v=u6FWL6YI1lU) | fr | cas nominal | faible | Aventure : nature, voix off et face caméra mélangés. |
| `lifestyle_vlog` | [CaseyNeistat](https://www.youtube.com/watch?v=Gnr2k-VvsCc) | en | échec attendu | moyen | Vlog dense aux coupes très rapides et à la musique probable : un cas où le pipeline doit refuser plutôt que livrer. |
| `sport_highlights` | [RMCSport](https://www.youtube.com/watch?v=lK6j4iZ5eFU) | fr | cas nominal | moyen | Débat sportif en direct devant un public : le cas « parole seule » le plus proche d'un clip possible. |
| `sport_highlights` | [The Overlap](https://www.youtube.com/watch?v=JR8YbYtB5pE) | en | cas nominal | élevé | Analyse à plusieurs, tactique ; extraits de match possibles. |
| `sport_highlights` | [Winamax Sport](https://www.youtube.com/watch?v=QIC9cNL-4qE) | fr | cas difficile | élevé | Débrief à plusieurs avec extraits du match : teste le refus des images sous droits. |
| `sport_highlights` | [Roland-Garros](https://www.youtube.com/watch?v=FRHXltgTDHo) | en | échec attendu | élevé | Match complet presque sans parole : montre ce que la parole ne voit pas. Test d'échec attendu, jamais de rendu publié. |

<!-- END GENERATED: golden bench -->

Les droits comptent même en usage interne. Les conférences TED, dont la licence interdit les extraits, ont été écartées. Le match complet et le vlog très monté servent d'échecs attendus. Aucun clip tiré d'un match ou d'un plateau télévisé ne doit être publié.

## 5. Ce qu'il ne faut pas construire, et pourquoi

| À ne pas construire | Pourquoi |
|---|---|
| Un coffre de notes, un graphe ou une base vectorielle de « savoir de montage » | Dix playbooks tiennent dans un prompt. La tentative précédente avait 29 notes ; une seule paire a été sélectionnée une fois, sans effet mesuré. La recherche ajoute des pannes sans données à retrouver. |
| Des autorités de signature et une gouvernance de l'apprentissage | Tout tourne dans un seul processus, et il n'existe aucun résultat à gouverner. La version précédente a bloqué le cadrage (bandes noires) au nom de la sécurité. |
| Un « directeur » qui monte librement | Il a échoué avant contrat. Le contrat par identifiants de mots est le filet de sécurité : le modèle répare dans un cadre fermé, il ne compose pas librement. |
| Un agent de recherche web libre par campagne | Une source exploitable sur quatre en septembre. Si un jour on enrichit le brief, ce sera un profil de niche en cache, sourcé, que l'utilisateur valide. |
| Un score ou un prédicteur de viralité | Aucun outil du marché n'a montré qu'il prédit ; le nôtre ne mesurerait que l'avis d'un modèle. ClipFactory montre « publiable, et pourquoi ». |
| Un modèle entraîné par type | Zéro étiquette. |
| Une bibliothèque de musique et d'effets sonores | Aucune licence n'est en place ; le risque juridique dépasse un gain non mesuré. |
| Un pipeline stream ou vlog visuel tout de suite | La demande existe, mais la méthode de base (fins, titre écrit) n'est pas encore réparée sur les types parlés, qui sont servables. |
| L'aspiration de vues sur TikTok ou Instagram | Conditions d'utilisation et droit ; les clients fourniront des liens ou des exports. |
| Des empreintes de noms privés dans le dépôt public | Une empreinte se retrouve par simple essai : elle confirme la présence d'un nom qu'on devine. Le garde-fou vit hors du dépôt. |

## 6. Le plan d'intégration en étapes mesurables

Ce plan suit la feuille de route existante (banc B0, spec B1 des fins de phrase, étapes E0 à E6 de l'audit de la méthode éditoriale). Une seule étape à la fois, chacune derrière un drapeau de retour arrière.

| Étape | Contenu | Critère de sortie | Ordre de grandeur |
|---|---|---|---|
| P0 (cette PR) | Playbooks, schéma, validateur relié au code, tests, deux documents | Tests verts ; aucun changement d'exécution | fait |
| P1 Mesurer | Les 40 notes B0 ; banc figé (privé) pour l'infopreneur, le développement personnel et les podcasts | Rendement de départ connu par type ; accord du juge mesuré | 2 à 3 h d'Augustin, 1 j d'agent |
| P2 Fins et méthode | Spec B1 et méthode éditoriale (E1 à E3) derrière `SELECTION_METHOD=editorial`, avec le bloc playbook dans la sélection et l'audit | Fins suspendues = 0 ; ≥ 90 % des durées dans la fourchette du type ; rendement ≥ départ + 20 points ; ≤ 0,15 $ par clip | 4 à 6 j |
| P3 Brief par type | Migration `campaigns.playbook_id` et `campaigns.brief jsonb` (accord d'Augustin), formulaire par type, validation de l'API depuis les YAML | Une campagne créée par type sans erreur ; le validateur tourne en CI | 2 à 3 j |
| P4 Titre écrit et mention publicitaire | Brancher l'overlay existant, ancré sur les mots du clip ; mention au début quand le brief l'exige | Sur le banc : note d'accroche en hausse, aucune hausse de `promesse_non_tenue` ; puis test de publication réelle | 2 j |
| P5 Juge par type | Contrôles du type et raisons fermées, en observation, puis filtre une fois κ atteint | κ ≥ 0,6 et rappel ≥ 0,8 par type | 2 j par type |
| P6 Retours utiles | Raisons fermées dans les votes clients ; exemples contrastés par campagne | Sur le banc et sur 3 campagnes réelles : baisse des raisons « hors brief » et « accroche faible » | 3 j |
| P7 Capacités propres aux types | Podcast : recadrage plan par plan. Humour : rire gardé. Tutoriel : zone active. Stream, si décidé : signaux du public et facecam au-dessus du jeu | Le blocage du type est levé, mesuré sur son banc | 2 à 10 j selon le type |
| P8 Vues | Table `clip_performance` alimentée par liens ou export | 30 publications par compte avant toute règle tirée des vues | 3 j |

Deux PR en brouillon recoupent ce plan. La PR #29 (labo hors production des effets : détection de visage, zoom ancré sur le visage, pastille de titre, resserrement des pauses, mot-clé souligné) fournit la matière de P4 et d'une partie de P7. Tant qu'elle n'est pas branchée au runner, les blocs correspondants restent « moteur seulement » ou « à construire » ici, et le validateur le vérifiera dès qu'ils changeront dans le code. La PR #30 (recherche de niche sourcée) enrichit le **brief** d'une campagne, pas les playbooks : un profil de niche n'est pas une règle de type.

Chaque étape passe par une PR en brouillon. Aucune migration ni écriture en base de production sans accord explicite.

## 7. Les niveaux d'effort : Rapide, Standard, Max

Le niveau d'effort règle **combien le système cherche et vérifie**, jamais la qualité minimale. Certaines règles ne se relâchent à aucun niveau :

- coupes ancrées sur les mots ;
- fin sur phrase terminée ;
- sous-titres vérifiés contre l'audio ;
- titre écrit fidèle aux mots du clip ;
- règles écrites du brief ;
- mention publicitaire.

| | Rapide | Standard | Max |
|---|---|---|---|
| Tours de sélection | 1 | 1, puis un second si moins de clips qualifiés que demandé | jusqu'à 3, chacun nourri des refus précédents |
| Candidats rendus | demandés + 1 | 2 × demandés | 4 × demandés |
| Audit éditorial | oui (≈ 0,01 $ par appel) | oui | oui |
| Vérification audio | oui | oui | oui |
| Juge vidéo | non | oui : observation, puis filtre une fois calibré | oui, avec réparation de fin avant rejet |
| Modèles | verrou de production | verrou de production | verrou de production ; un modèle plus cher seulement si le banc du type le justifie |
| Coût direct par clip | ≈ 0,03 à 0,05 $ (projection) | ≈ 0,05 à 0,10 $ (projection) | ≈ 0,15 à 0,31 $ (mesuré sur la méthode éditoriale économique, 3 tours compris) |
| Attente supplémentaire | la plus courte | ≈ 20 s de vérifications par candidat, parallélisables | plusieurs tours de sélection d'environ une minute |

**Lecture.**

- **Max ne veut pas dire « modèles premium ».** Sur les mêmes sources, les modèles premium ont coûté 6,24 $ pour 6 clips, contre 1,40 $ pour les modèles économiques, pour le même 4 sur 6 jugés publiables.
- **Les coûts directs restent petits face au prix.** Le cas proche de Max qui a été mesuré (méthode économique, 3 tours) revient à 0,011 à 0,026 $ par minute de source. L'offre Starter rapporte environ 0,10 € par minute (hors transcription, calcul et stockage). Max n'a donc pas besoin de coûter plus de crédits : son vrai coût est l'attente.
- **Le niveau d'effort ne répare pas un type pas prêt.** Plus de tours ne donnent au pipeline ni le chat d'un stream, ni le rire d'un spectacle, ni les images d'un vlog.

## 8. Ce que je contredis

1. **« Il faut un second cerveau. »** Le goulot n'est pas le savoir, c'est la mesure et la méthode. La première version a échoué en construisant de la confiance pour des données absentes. Je propose des règles sourcées, des étiquettes humaines et un banc ; pas de coffre de notes ni d'agent libre.
2. **« Trier les campagnes par niche. »** On trie par **format** ; la niche va dans le brief. « Lifestyle et développement personnel » recouvre deux formats : la moitié parlée est servable aujourd'hui (`personal_development`, ordre 2), la moitié visuelle ne l'est pas (`lifestyle_vlog`, ordre 9).
3. **« Pousser les briefs au plus loin. »** Seulement jusqu'où quelque chose lit et vérifie chaque champ. Un champ décoratif ajoute de la friction sans changer les clips. Par défaut, seul le type est obligatoire en plus de l'existant ; chaque type en exige 2 à 4.
4. **« L'infopreneur est prêt. »** Non : il est le plus proche, pas prêt.
   - Sur ses sources, la méthode produit a laissé 11 fins suspendues sur 16, et le juge n'a jugé publiable qu'un clip sur 16.
   - Le seul échantillon de vues réelles va dans le même sens. Sur 5 versions d'une publication, la gagnante (1,6 M de vues, contre 149 k à 291 k pour les autres) avait un titre écrit, 12 coupes en 16 s et un plein cadre vertical. Les perdantes n'avaient pas de titre écrit, étaient recadrées avec des bandes noires et avaient de 0 à 7 coupes.
   - Notre sortie actuelle n'a ni titre écrit ni montage d'histoire. Cela ne change pas l'ordre des types, mais l'ordre des chantiers : le titre écrit passe avant tout effet visuel.
5. **L'échantillon d'agence est un indice, pas une preuve.**
   - Il compte 8 publications d'un seul compte et un seul gagnant.
   - Chaque version diffère par plusieurs choses à la fois. Le gagnant est un montage d'images personnelles courtes, pas un extrait de vidéo longue.
   - Je n'en tire ni la durée idéale (16 s) ni une cadence de coupe. J'en tire deux tests : titre écrit, montage d'histoire.
6. **Le stream.** La demande existe : 23 campagnes de streamers ouvertes le 10/12/2026 sur la plateforme étudiée. Le pipeline y est aveugle (pas de chat, pas de rediffusions de plusieurs heures, pas de mise en page facecam au-dessus du jeu) : ne pas le vendre maintenant. Je le place pourtant **avant le vlog visuel**. Ses signaux manquants sont connus et récupérables : clips des spectateurs triés par vues, chat, pics audio. Pour le vlog visuel, le format qui gagne pourrait être un autre produit (un montage de rushes), à valider auprès du marché.
7. **« Max = meilleure qualité. »** Rien ne le montre encore. Les modèles premium n'ont pas battu les modèles économiques, et plus de tours coûtent surtout de l'attente. Max doit d'abord prouver son gain sur le banc de chaque type.
8. **Les durées.** Le prompt produit demande 12 à 25 s ; la méthode éditoriale 22 à 58 s ; le juge préfère 26 à 50 s ; les publications de l'agence durent 11 à 19 s. Il n'y a pas une bonne durée : celle du brief prime, et le banc tranche par type.
9. **Les effets du podcast de référence.** La vidéo de montage donnée en référence utilise un flash « CRT » et un clignotement ; l'audit des effets les refuse pour du contenu parlé, sans mesure d'un côté comme de l'autre. Je garde le refus et propose un test à l'aveugle avant tout ajout.
10. **Les règles d'originalité des plateformes** font du montage une condition de diffusion, pas un bonus. Instagram retire des recommandations les comptes qui republient surtout le travail d'autrui (avril 2026), TikTok exclut du fil Pour toi ce qui n'apporte rien de neuf, YouTube exige un apport visible même avec permission. Un titre écrit et un recadrage soigné sont le minimum ; des sous-titres seuls ne suffisent peut-être pas.
11. **Le banc golden dans le dépôt public.** La spec B0 veut la liste golden hors du dépôt ; la demande voulait des URL dans ce document. J'ai publié des candidates publiques sans lien connu avec des clients ou des prospects ; la liste figée reste privée. À trancher par Augustin.

**Ordre de lancement proposé :**

1. infopreneur et business (bêta) ;
2. développement personnel parlé ;
3. podcasts, en français d'abord ;
4. conférences ;
5. tutoriels ;
6. humour ;
7. actualité ;
8. stream ;
9. vlog visuel ;
10. sport.

Les trois premiers sont les priorités du fondateur, et l'ordre les respecte. La seule inversion porte sur la moitié visuelle du lifestyle, placée après le stream pour les raisons du point 6.

## 9. Limites de ce document

- Aucune note humaine. Les chiffres de qualité viennent d'un juge automatique sur 18 clips (deux sources) et du rapport automatique du banc B0 (16 clips), repris d'un audit interne sans relecture du rapport d'origine.
- L'échantillon d'agence est minuscule, et ses vues sont des compteurs publics lus des mois après publication.
- Les coûts par niveau d'effort sont des projections, sauf le cas économique mesuré à 3 tours.
- Les pages publiques ont été lues le 21/12/2026 ; quelques pages officielles n'ont pas pu être relues directement (le texte de la loi française sur l'influence commerciale, la page de la FTC lue par un outil) et sont signalées comme telles dans `references.yaml`.
- Les tailles d'effort (en jours) sont des ordres de grandeur, pas des engagements.
