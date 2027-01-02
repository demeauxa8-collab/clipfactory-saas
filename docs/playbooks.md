# Playbooks éditoriaux : le guide des types de campagne

> Les playbooks sont des **données versionnées** dans `playbooks/` : un fichier YAML par type de campagne, contrôlé par `playbooks/validate.py` et ses tests. Ce guide en donne la lecture humaine. Les fiches de la seconde moitié sont **générées** depuis les YAML (`python playbooks/render_docs.py`) : on ne les modifie jamais à la main.
>
> État au 21/12/2026 : dix brouillons (version 0.1.0). **Le pipeline ne les lit pas encore.** Chaque bloc dit ce qui est « fait aujourd'hui » et ce qui reste à construire. L'architecture, la boucle d'apprentissage et le plan d'intégration sont dans [`docs/second-brain.md`](second-brain.md).

## En une minute

- **Dix types**, choisis d'après le **format** de la source (qui parle, ce que l'on voit), pas d'après le sujet. Le sujet va dans le champ `niche` du brief.
- **Aucun type n'est prêt au sens fort.** L'infopreneur est le plus proche et part en premier, en bêta. Viennent ensuite le développement personnel parlé et les podcasts, les trois priorités du fondateur. Le stream, le vlog visuel et le sport ne sont pas servables aujourd'hui.
- **Rien n'est calibré.** Zéro note humaine n'existe. Les poids, les durées et les seuils sont des a priori, et chaque valeur dit d'où elle vient.
- **Chaque type a son brief.** Un brief commun (les 7 colonnes actuelles et 10 champs proposés) est complété par 2 à 4 champs propres au type. Chaque champ est lu par une étape précise du pipeline.

## Choisir le type : trier les campagnes

Le type décide la mise en page, les signaux à lire, les contrôles du juge et les champs du brief. Ce sont des questions de **format**. Un podcast business et un podcast humour se cadrent pareil ; un infopreneur et un coach de vie se montent pareil. La niche change le brief et les garde-fous (chiffres de gains, conseils de santé), pas la mécanique.

1. **La valeur est-elle dans la parole ?** Si elle est surtout dans l'image, le son du jeu ou le chat : `lifestyle_vlog`, `stream_gaming` ou `sport_highlights`. Aucun des trois n'est servable aujourd'hui.
2. **Combien de voix ?** Deux ou plus pendant une bonne part de la vidéo : `podcast_interview`. Exceptions : un débat d'actualité va en `news_commentary`, un spectacle sur scène en `comedy_humor`.
3. **Une seule voix :**
   - sur une scène, devant un public : `conference_talk` ;
   - avec un écran partagé qui porte le contenu : `education_tutorial` ;
   - un humoriste sur scène : `comedy_humor` ;
   - qui parle d'argent, de vente, de business : `infopreneur_business` ;
   - qui parle de sa vie, de mental, de relations : `personal_development`.

Chaque YAML porte ces règles dans `routing` (indices et types voisins), pour qu'un futur classifieur automatique propose le type au moment de créer la campagne et que l'utilisateur le confirme.

**« Lifestyle et développement personnel » recouvre deux formats.** La moitié parlée (une personne qui raconte et tire une leçon) est servie aujourd'hui par `personal_development`. La moitié visuelle (voyage, routine filmée, défi) relève de `lifestyle_vlog`, qui n'est pas prêt.

## Le brief commun

Le brief commun est défini dans `playbooks/brief-base.yaml`. Le validateur vérifie que les champs stockés correspondent exactement aux colonnes de `public.campaigns`, à leurs limites de longueur et aux limites du nettoyage des prompts (`sanitize_campaign`).

| Champ | Aujourd'hui | Limite | Lu aujourd'hui par | Lu demain par |
|---|---|---|---|---|
| `name` | colonne | 80 car. | prompt de sélection | prompt, rapport de livraison |
| `audience` | colonne | 400 car. | prompt, score | prompt, audit, juge, score |
| `niche` | colonne | 120 car. | prompt, score | prompt, score |
| `tone` | colonne | 120 car. | prompt | prompt, audit |
| `goal` | colonne | 400 car. | prompt, score | prompt, audit, score |
| `avoid_topics` | colonne | 20 × 80 car. | prompt, score | prompt, audit, juge, score |
| `example_hooks` | colonne | 10 × 160 car. | prompt | prompt, audit |
| `playbook_id` | proposé, obligatoire | 10 types | — | formulaire, prompt, audit, rendu, juge |
| `language` | proposé | fr, en | — | transcription, prompt, juge |
| `platforms` | proposé | TikTok, Reels, Shorts | — | rendu, contrôle, légende |
| `duration_min_s`, `duration_max_s` | proposé | 12 à 60 s | — | prompt, contrôle |
| `required_caption_text` | proposé | 10 × 150 car. | — | légende, contrôle |
| `disclosure` | proposé | requise par défaut | — | rendu, légende, juge |
| `claims_policy` | proposé | 3 niveaux | — | prompt, audit, juge |
| `music_policy` | proposé | 2 niveaux | — | prompt, juge |
| `rights_basis` | proposé | 4 cas | — | formulaire, rapport |

Quatre règles tiennent l'ensemble :

1. **Un champ que rien ne lit est refusé** par le validateur (`consumed_by`). Un champ décoratif ajoute de la friction sans rien changer aux clips.
2. **Seule une règle écrite dans le brief compte.** C'est la règle des plateformes de campagnes : une règle donnée ailleurs n'est pas un motif de refus. Les champs proposés reprennent donc les motifs de refus documentés : mauvaise durée, mention absente ou reformulée, mention publicitaire absente, musique protégée.
3. **Pas d'option pour cacher une collaboration payée.** La mention publicitaire est requise par défaut. La plateforme de campagnes étudiée la demande au début du clip et en fait un motif de refus « quel que soit le brief » ; la FTC la veut dans la vidéo elle-même ; la loi française sur l'influence commerciale impose une mention explicite (texte officiel non relu ici, à vérifier). ClipFactory ne proposera pas l'option inverse, même si un brief la demande.
4. **Formulaire court d'abord.** L'interface montre le type, puis les champs obligatoires du type ; les règles de campagne restent repliées sous « Règles de la campagne (facultatif) ».

Les champs proposés n'existent pas en base. Il faut une migration (`campaigns.playbook_id` et `campaigns.brief jsonb`) que seul Augustin peut valider ; elle est décrite dans `docs/second-brain.md`.

## Les niveaux de preuve

Chaque critère, règle, durée ou contrôle porte un objet `evidence`. Le validateur refuse un niveau que ses sources ne justifient pas.

| Niveau | Sens | Exigence vérifiée |
|---|---|---|
| `measured` | mesuré sur nos données (bibliothèque privée, échantillon d'agence) | cite au moins un agrégat de `library-stats.yaml` |
| `cited` | dit par une source primaire : politique de plateforme, règle d'une plateforme de campagnes, article scientifique, notre propre code | une source primaire vérifiée (fiabilité V) |
| `practice` | pratique de métier décrite par des éditeurs d'outils, des agences ou les vidéos de référence du fondateur | au moins une source, jamais uniquement non vérifiée |
| `hypothesis` | notre raisonnement, à tester sur le banc | rien : c'est dit franchement |

Chaque source de `references.yaml` porte une **citation mot pour mot**. La plupart ont été retrouvées par un script dans le texte même de la page le 21/12/2026 ; les rares exceptions sont signalées. Une citation qui ne dit pas ce qu'on lui fait dire est un bug.

Les agrégats de `library-stats.yaml` ne contiennent aucun identifiant de clip, de vidéo, de chaîne ou de prospect. La bibliothèque privée compte 157 clips, **zéro note humaine** et aucune vue. L'échantillon d'agence compte 8 publications d'un seul compte.

## « Fait aujourd'hui » : la colonne de vérité

Chaque préréglage de montage dit, bloc par bloc, ce que le runner de production sait faire. Ce n'est pas déclaratif : `validate.py` relit le code et recalcule chaque niveau.

- **fait aujourd'hui** (`supported`) : le runner le produit déjà. Exemples : visage verrouillé, `fit_blur`, coupe sèche, fondu blanc entre deux segments quand la scène change, thème de sous-titres `standard_karaoke`, aucun second sous-titrage sur une source déjà sous-titrée.
- **moteur seulement** (`partial`) : le moteur de rendu EDL sait le faire, mais le runner ne l'émet jamais, ou seulement dans son propre cas. Exemples : les autres thèmes de sous-titres, le thème `none` (posé seulement sur une source déjà sous-titrée, jamais au choix de la campagne), le zoom `punch_in` (centré, pas ancré sur le visage), le cadrage `screen_focus`.
- **à construire** (`planned`) : rien n'existe. Exemples : titre écrit (le code d'overlay existe mais n'est pas branché), resserrement des silences, locuteur actif, facecam au-dessus du jeu, mot-clé surligné d'une seconde couleur.

Les effets refusés pour du contenu parlé sont bannis de tous les types : `flash`, `shake`, `blur`, `color_pop`, `hard_impact`, `speed_ramp`, ainsi que le glitch, le décalage RVB, le zoom lent permanent et le grain. Le `punch_in` reste encadré : une fois toutes les 6 s au plus, jamais dans les 1,5 premières secondes ni la dernière, échelle de 1,15 au plus.

## Le juge : une liste fermée de raisons

`playbooks/reasons.yaml` reprend les 12 raisons du banc golden B0 (le validateur vérifie qu'elles sont identiques au code), la raison `contenu_explicite` du juge de la méthode éditoriale, et 7 raisons proposées pour les contrôles propres aux types : `sens_deforme`, `musique_protegee`, `images_sous_droits`, `donnees_privees`, `attribution`, `preuve_illisible`, `mauvais_locuteur`. Le juge, la page de notation à l'aveugle et, plus tard, les retours clients partagent cette liste : c'est ce qui rend les trois comparables.

Chaque type contrôle obligatoirement la fin (`fin_coupee`), la première cause d'échec mesurée. Les contrôles propres au type viennent en plus. Tant que l'accord avec des notes humaines n'est pas mesuré, le juge trie et ne bloque que sur les motifs fatals.

## Modifier un playbook

1. Modifier le YAML. Toute affirmation nouvelle porte son niveau de preuve et ses sources ; une source nouvelle va dans `references.yaml` avec sa citation mot pour mot.
2. Monter `playbook_version` : patch pour une formulation, mineure pour une règle, majeure pour un changement de grille ou de durées.
3. Lancer, depuis la racine du dépôt :

   ```bash
   uv run --with jsonschema --with pyyaml python playbooks/validate.py
   uv run --with jsonschema --with pyyaml python playbooks/render_docs.py
   uv run --with pytest --with jsonschema --with pyyaml pytest playbooks/tests
   ```

4. Le statut `reviewed` est réservé à un playbook relu par Augustin. Des poids `calibrated` exigent `reviewed` et des notes humaines.
5. Un changement de poids, de durées ou de règles de sélection passe par le banc golden du type avant d'être activé (protocole dans `docs/second-brain.md`).

## Confidentialité : le garde-fou reste hors du dépôt

Le dépôt est public. Une version précédente publiait les empreintes SHA-256 d'identifiants privés pour vérifier qu'ils n'apparaissaient pas. Une empreinte d'identifiant ou de nom se retrouve par simple essai : quiconque devine un candidat (une vidéo, un prospect) peut confirmer sa présence. Ces empreintes ont été retirées avant le premier commit.

Le garde-fou vit désormais hors du dépôt :

- `playbooks/validate.py` lit, si elle est définie, la variable `CLIPFACTORY_PRIVATE_DENYLIST` : le chemin d'un fichier texte privé, un jeton par ligne (identifiants de sources, chaînes, noms de prospects, textes de références privées). Il vérifie que les YAML, le schéma et les deux documents n'en contiennent aucun, et n'affiche jamais le jeton trouvé (les journaux de CI sont publics eux aussi).
- Sans la variable, seul le contrôle générique tourne : chemins locaux, e-mails, identifiants de clips, UUID, identifiants de publications.
- `playbooks/.gitignore` ignore tout fichier `*denylist*` ou `.private*` posé par erreur dans le dossier.

Ce qu'on n'écrit jamais ici : un nom de prospect ou de client, un chemin local, un identifiant ou un titre de vidéo de la bibliothèque privée, un extrait de transcription privée, le nom, les textes ou les identifiants des publications de l'agence.

<!-- BEGIN GENERATED: playbook cards (python playbooks/render_docs.py) -->

## Vue d'ensemble

| Ordre | Type | Préparation | Preuve de qualité | Ce qu'on sait servir aujourd'hui |
|---|---|---|---|---|
| 1 | Infopreneur et business (face caméra) (`infopreneur_business`) | partiel | juge automatique seulement | Extraits continus et sous-titrés d'une personne qui parle face caméra (FR ou EN, source de 30 min au plus en Starter, 60 min en Pro), sans titre écrit ni montage d'histoire. |
| 2 | Développement personnel et lifestyle parlé (`personal_development`) | partiel | aucune | Extraits continus d'une personne qui parle face caméra ou en voix off lisible, sans titre écrit, sans contrôle de la limite de santé. |
| 3 | Podcast et interview (deux voix ou plus) (`podcast_interview`) | partiel | juge automatique seulement | Podcasts filmés en plan fixe sur une personne ou en plan large (fit_blur), épisodes de 60 min au plus ; les sources déjà montées en multi-caméra ne sont recadrées qu'une fois par segment. |
| 4 | Conférence, keynote, discours (`conference_talk`) | partiel | aucune | Orateur seul sur un plan serré, idées comprises sans diapositive, droits confirmés par écrit. |
| 5 | Éducation et tutoriel (`education_tutorial`) | partiel | aucune | Cours face caméra et tutoriels dont l'écran reste lisible en plein cadre (fit_blur), sans lecture du texte à l'écran. |
| 6 | Humour sur scène et sketchs parlés (`comedy_humor`) | partiel | aucune | Blagues dont la chute est dans les mots, humoriste en plan serré ; le rire du public est coupé 0,4 s après le dernier mot. |
| 7 | Actualité, débat, réaction (`news_commentary`) | partiel | aucune | Une émission qui clippe ses propres images (chronique, plateau dont elle détient les droits), sans images de tiers. |
| 8 | Stream et gaming (Twitch, Kick, rediffusions YouTube) (`stream_gaming`) | pas prêt | aucune | Aucun. Seule exception : un streamer qui raconte une histoire face caméra, traité comme personal_development. |
| 9 | Lifestyle visuel et vlog (`lifestyle_vlog`) | pas prêt | juge automatique seulement | Aucun pour le vlog visuel. Un vlog où la personne parle face caméra se traite avec personal_development. |
| 10 | Sport : débriefs, consultants, moments de match (`sport_highlights`) | pas prêt | aucune | Aucun pour les actions de jeu. Un débrief parlé sans image de match se traite avec les garde-fous de news_commentary. |

## Les fiches, dans l'ordre de lancement

### 1. Infopreneur et business (face caméra) — `infopreneur_business`

**Préparation : partiel** · preuve de qualité de nos clips : juge automatique seulement · version 0.1.0 (draft)

Une personne seule, ou qui mène son propre format, enseigne, prouve un résultat ou raconte un parcours : business, argent, e-commerce, marketing, vente. La valeur tient dans une phrase (promesse, chiffre, méthode, erreur) ou dans une histoire courte (pari, épreuve, preuve). C'est le format que le pipeline connaît le mieux et une priorité du fondateur.

- **Ce qu'on sait servir aujourd'hui :** Extraits continus et sous-titrés d'une personne qui parle face caméra (FR ou EN, source de 30 min au plus en Starter, 60 min en Pro), sans titre écrit ni montage d'histoire.
- **Pourquoi ce niveau :** Le format le plus proche de ce que sait faire le pipeline : la parole porte la valeur et un seul visage suffit. Mais sur les sources de ce type, la méthode produit a laissé 11 fins suspendues sur 16 et le juge n'a jugé publiable qu'un clip sur 16 ; la méthode éditoriale n'est pas portée ; et le seul échantillon de vues réelles montre une version gagnante avec titre écrit et montage d'histoire, deux choses que nous ne faisons pas. À lancer en premier, comme bêta.
- **Bloquant :** Fins sur phrase terminée (spec B1, phrases ponctuées de la méthode éditoriale) : 11 fins suspendues sur 16 au banc B0. (M) ; Titre écrit des 3 premières secondes, vérifié contre les mots du clip ; le code d'overlay existe mais n'est pas branché. (M)
- **À faire ensuite :** Porter la méthode éditoriale (audit, vérification audio, juge qui filtre) dans le runner, derrière un flag. (L) ; Montage d'histoire : 2 à 3 segments éloignés, carte écrite de saut dans le temps, appel à l'action final ; à tester avant de généraliser. (L) ; Champs du type (promesse autorisée, appel à l'action, politique de chiffres) non stockés aujourd'hui. (M) ; Aucune note humaine : poids, durées et seuil du juge restent des hypothèses. (M)

**Quand choisir ce type.** Indices : Une seule personne parle la plupart du temps, face caméra ou en voix sur des visuels · Le sujet est l'argent, le business, la vente ou le marketing · Une offre apparaît souvent à la fin : formation, coaching, lien en bio.
- vers `personal_development` : Même format, mais le sujet est la vie personnelle (habitudes, mental, relations) : prendre personal_development, dont les garde-fous de santé diffèrent.
- vers `podcast_interview` : Deux voix ou plus pendant une part importante de la vidéo : prendre podcast_interview, même si le sujet est le business. Le cadrage et l'attribution priment sur la niche.
- vers `conference_talk` : Sur une scène, devant un public, avec des diapositives : prendre conference_talk.

**Signaux.** speech (forte, lu) · visual (moyenne, en partie) · on_screen_text (moyenne, en partie) · audience_heatmap (faible, lu)

**Brief propre au type.** Le brief de ce type dit QUI convaincre, QUELLE promesse est permise et ce qu'on n'affirme jamais (gain garanti, chiffre sans contexte). Les règles de campagne (durée, mentions, mention publicitaire) viennent du brief commun.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `audience` (commun) — Audience visée | oui | text | oui | selection_prompt, editorial_audit, judge, score |
| `goal` (commun) — Objectif | oui | text | oui | selection_prompt, editorial_audit, score |
| `claims_policy` (commun) — Chiffres et promesses | oui | enum | non | selection_prompt, editorial_audit, judge |
| `allowed_promise` — Promesse autorisée | oui | text | non | selection_prompt, editorial_audit, judge |
| `cta_policy` — Appel à l'action | non | enum : no_cta, caption_only, on_screen_end | non | render, post_caption, editorial_audit |

**Grille de sélection** (poids non calibrés, somme 1) : Valeur autonome, chute complète 0,22 (mesuré) · Enjeu dans les 3 premières secondes 0,2 (pratique) · Spécificité 0,16 (pratique) · Conformité au brief 0,14 (cité) · Histoire courte complète 0,1 (mesuré) · Preuve lisible 0,1 (pratique) · Angles différents 0,08 (cité).

**Exclusions :** Salutation ou présentation (refus, `accroche_faible`) ; Gain chiffré sans contexte (refus, `hors_brief`) ; Vente avant la valeur (refus, `chute_absente`) ; Ouverture dépendante (refus, `ouverture_sans_contexte`) ; Fin coupée (refus, `fin_coupee`).

**Durée :** 15 à 50 s, idéal 28 s (mesuré). Deux signaux faibles et opposés. Le juge préfère les extraits éditoriaux de 26 à 50 s (médianes 30-33 s contre 17 s pour la méthode produit). Le seul échantillon de vues réelles (8 posts d'un compte) dure 11 à 19 s, gagnant à 16 s, mais c'est un montage, pas un extrait. Fourchette volontairement large ; la durée du brief prime ; à trancher en comparant 20 s et 35 s sur le banc puis en publication réelle.

**Structures :** Affirmation puis preuve (principale) · Erreur puis correction (principale) · Récit de parcours (principale) · Montage d'histoire (secondaire) · Liste courte (secondaire).

**Accroches :**
- L'erreur qui coûte — les deux, force forte (pratique) : « L'erreur n°1 des débutants en e-commerce, et ce qu'elle leur coûte. »
- Vérité contre-intuitive — les deux, force forte (pratique) : « Pourquoi publier tous les jours peut freiner votre croissance. »
- Le pari moqué — titre écrit, force forte (mesuré) : « Il a quitté son CDI pour sa boutique. Personne n'y croyait. »
- Avant, après — titre écrit, force forte (pratique) : « De zéro vente à une vente par jour : l'ordre exact qu'elle a suivi. »
- Résultat puis comment — les deux, force correcte (pratique) : « Une seule page a doublé ses inscriptions : voilà ce qu'elle contient. »
- Avertissement — les deux, force correcte (pratique) : « Arrêtez de lancer des pubs avant d'avoir vérifié ce chiffre. »
- Le secret — titre écrit, force faible (pratique) : « Ce que les banques ne disent pas sur le découvert. »

**Ouverture :**
- Aucune salutation ni présentation dans les 2 premières secondes.
- La première phrase pose un sujet identifiable et une raison de rester : chiffre, promesse, contradiction.
- Un titre écrit apparaît dès la première seconde, différent de la phrase prononcée et soutenu par les mots du clip.
- La première image montre un visage expressif ou la preuve, jamais un écran noir ou un plan d'attente.

**Fin :**
- Le clip finit sur une phrase terminée qui répond à la promesse d'ouverture.
- La valeur est livrée avant tout appel à l'action ; s'il est permis, l'appel à l'action tient dans les dernières secondes.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté) | fait aujourd'hui |
| Sous-titres | thème `standard_karaoke`, 3 mots par groupe | fait aujourd'hui |
| Titre écrit | oui, 10 mots au plus, de 0,2 à 3 s | à construire |
| Rythme | resserré | à construire |
| Effets | punch_in ×2 au plus, un toutes les 6 s, échelle 1,1 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Visage verrouillé, plein cadre vertical ; fit_blur quand une capture ou un graphique porte la preuve. Jamais de bandes noires : dans l'échantillon d'agence, les quatre versions perdantes étaient recadrées avec des bandes noires.

**Juge :**
- La dernière phrase est-elle terminée et répond-elle à la promesse ? — bloquant, `fin_coupee`, llm_video
- Le titre et l'ouverture promettent-ils ce que le clip livre vraiment, mécanisme compris ? — bloquant, `promesse_non_tenue`, llm_text
- Chaque affirmation et chaque chiffre du titre écrit sont-ils dits dans le clip ? — bloquant, `promesse_non_tenue`, llm_text
- Un inconnu comprend-il le sujet dès la première phrase ? — bloquant, `ouverture_sans_contexte`, llm_video
- Chaque montant de gains respecte-t-il la politique de chiffres du brief, avec sa durée et son contexte ? — bloquant, `hors_brief`, llm_text
- Si une capture ou un chiffre est montré, se lit-il sur un téléphone ? — majeur, `preuve_illisible`, llm_video
- Négations, chiffres et noms propres sont-ils justes dans les sous-titres ? — majeur, `sous_titres`, llm_video

**Plateformes et campagnes :**
- all_short_form : Un extrait brut republié sans rien ajouter est le format le plus exposé : TikTok l'exclut du fil Pour toi, Instagram retire des recommandations les comptes qui republient surtout le travail d'autrui (filigrane, bordure, vitesse ou crédit ne suffisent pas), YouTube exige un apport visible même avec la permission du créateur. Un titre écrit qui n'est pas la transcription est un apport ; des sous-titres seuls, rien ne dit que cela suffise.
- youtube_shorts : Les Shorts vont jusqu'à 3 minutes, mais un Short de plus d'une minute visé par une revendication de droits est bloqué partout : rester à 60 s au plus.
- tiktok : Une publication rémunérée doit activer le réglage de divulgation de contenu commercial du compte qui publie ; ClipFactory ne peut que le rappeler.
- Exigences fréquentes : 9:16, durée fixée par le brief (modèle public : 15 à 60 s), sous-titres incrustés, son activé ; Images uniquement depuis le dossier de la campagne ; Mention et hashtag copiés mot pour mot dans la légende ; Mention publicitaire claire au début du clip ; Preuve de statistiques après publication.
- Refus fréquents : Détail du brief manquant : accroche, mention, durée, élément interdit ; Mention publicitaire absente ; Même publication soumise à deux campagnes ; Lien soumis plus de 30 minutes après publication ; Montage réutilisé d'une autre campagne.
- Sur la plateforme étudiée, 44 campagnes « business ou marque personnelle » étaient ouvertes le 14/12/2026, payées surtout 1 à 2 $ les 1 000 vues ; une règle écrite ailleurs que dans le brief ne vaut pas refus. Chiffres publiés par la plateforme elle-même.

**Banc golden proposé :** [Olivier Roland](https://www.youtube.com/watch?v=q2Tz8rYecYs) (fr, nominal) · [Olivier Roland](https://www.youtube.com/watch?v=3N8Xx4xpbTo) (fr, nominal) · [Alex Hormozi](https://www.youtube.com/watch?v=tHSsOquoU5U) (en, nominal) · [Alex Hormozi](https://www.youtube.com/watch?v=oUmxbNB6BH0) (en, stress)

**Limites des preuves.** 83 clips de la bibliothèque relèvent de ce type, issus de quatre vidéos, sans note humaine ni vue. Le seul signal de vues réelles vient de 8 posts d'un même compte d'agence, dont 5 versions d'une publication : un gagnant, aucune puissance statistique, plusieurs différences à la fois. Les formules d'accroche viennent d'une vidéo d'agence qui vend ce service : pratique de métier, pas mesure.

### 2. Développement personnel et lifestyle parlé — `personal_development`

**Préparation : partiel** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Une personne parle de sa vie et de la nôtre : habitudes, discipline, mental, relations, argent personnel, sens. Le format est le même que l'infopreneur (une voix, un visage), mais la valeur est une leçon de vie ou une émotion, et le risque propre au type est la santé : un conseil psychologique ou médical sorti de son contexte. C'est la moitié « parlée » de la priorité « lifestyle et développement personnel » du fondateur.

- **Ce qu'on sait servir aujourd'hui :** Extraits continus d'une personne qui parle face caméra ou en voix off lisible, sans titre écrit, sans contrôle de la limite de santé.
- **Pourquoi ce niveau :** Même format que l'infopreneur, donc même support du pipeline ; mais aucun clip de ce type n'a jamais été produit ni noté, et le contrôle propre au type (la limite de santé) n'existe pas. Les deux blocages de l'infopreneur (fins de phrase, titre écrit) valent ici aussi.
- **Bloquant :** Fins sur phrase terminée (spec B1). (M) ; Titre écrit vérifié contre les mots du clip. (M) ; Champ de limite de santé et contrôle par le juge. (S)
- **À faire ensuite :** Premier passage sur le banc golden du type avec notation à l'aveugle. (M)

**Quand choisir ce type.** Indices : Une seule voix, face caméra ou en voix off sur des images · Le sujet est la vie personnelle : habitudes, mental, relations, motivation · Souvent une histoire personnelle qui débouche sur une leçon.
- vers `infopreneur_business` : Si le sujet est d'abord l'argent, la vente ou une offre business : prendre infopreneur_business.
- vers `lifestyle_vlog` : Si la valeur est dans les images (voyage, routine filmée, défi) plus que dans la parole : prendre lifestyle_vlog, qui n'est pas prêt.
- vers `podcast_interview` : Deux voix ou plus : prendre podcast_interview.

**Signaux.** speech (forte, lu) · visual (moyenne, en partie) · audio_event (faible, absent)

**Brief propre au type.** Le brief dit à qui l'on parle, quelle leçon est permise et où passe la limite de santé : on ne clippe pas un conseil médical ou psychologique hors contexte.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `audience` (commun) — Audience visée | oui | text | oui | selection_prompt, editorial_audit, judge, score |
| `claims_policy` (commun) — Chiffres et promesses | oui | enum | non | selection_prompt, editorial_audit, judge |
| `health_advice_policy` — Conseils de santé | oui | enum : no_health_advice, personal_experience_only, professional_speaker | non | selection_prompt, editorial_audit, judge |
| `lesson_style` — Forme de la leçon | oui | enum : story_then_lesson, direct_advice, both | non | selection_prompt, editorial_audit |

**Grille de sélection** (poids non calibrés, somme 1) : Leçon complète 0,24 (mesuré) · Accroche où l'on se reconnaît 0,2 (pratique) · Sincérité 0,16 (hypothèse) · Conformité au brief 0,14 (cité) · Histoire courte complète 0,14 (mesuré) · Angles différents 0,12 (cité).

**Exclusions :** Conseil de santé hors contexte (refus, `hors_brief`) ; Culpabilisation (pénalité, `hors_brief`) ; Salutation (refus, `accroche_faible`) ; Ouverture dépendante (refus, `ouverture_sans_contexte`) ; Fin coupée (refus, `fin_coupee`).

**Durée :** 15 à 55 s, idéal 30 s (pratique). Aucune donnée interne sur ce type. Le modèle de brief public propose 15 à 60 s ; les 8 posts d'agence (thème réussite et mode de vie) durent 11 à 19 s, mais ce sont des montages. Valeurs de départ à tester.

**Structures :** Histoire puis leçon (principale) · Problème puis recadrage (principale) · Montage d'histoire (secondaire) · Trois conseils (secondaire).

**Accroches :**
- Contre-pied — les deux, force forte (pratique) : « Chercher le confort vous rend plus fatigué, pas moins. »
- Question qu'on se pose — phrase d'ouverture, force forte (pratique) : « Pourquoi tu ne changes pas alors que tu sais quoi faire ? »
- Personne n'y croyait — titre écrit, force forte (mesuré) : « On lui disait qu'il ne tiendrait pas un mois. »
- Ce que ça coûte — les deux, force correcte (pratique) : « Chaque soir sur ton téléphone a un prix le lendemain. »

**Ouverture :**
- Aucune salutation ni annonce de la vidéo dans les 2 premières secondes.
- La première phrase pose une situation que l'audience reconnaît, ou une contradiction.
- Un titre écrit dès la première seconde, fidèle aux mots du clip.

**Fin :**
- Le clip finit sur la leçon dite, pas sur l'histoire qui y mène.
- Dernière phrase terminée.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté) | fait aujourd'hui |
| Sous-titres | thème `standard_karaoke`, 3 mots par groupe | fait aujourd'hui |
| Titre écrit | oui, 10 mots au plus, de 0,2 à 3 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,08 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Visage verrouillé plein cadre ; fit_blur pour les passages en voix off sur des images larges. Jamais de bandes noires.

**Juge :**
- La leçon est-elle dite en entier avant la fin ? — bloquant, `fin_coupee`, llm_video
- Un inconnu comprend-il la situation dès la première phrase ? — bloquant, `ouverture_sans_contexte`, llm_video
- Le clip respecte-t-il la limite de santé du brief, sans transformer une expérience en prescription ? — bloquant, `hors_brief`, llm_text
- Le titre écrit dit-il seulement ce que la personne dit dans le clip ? — bloquant, `promesse_non_tenue`, llm_text
- Les négations sont-elles justes ? Une négation perdue inverse une leçon. — majeur, `sous_titres`, llm_video

**Plateformes et campagnes :**
- all_short_form : Republier sans apport expose le compte aux règles de contenu non original (TikTok, Instagram, YouTube) ; le titre écrit et le recadrage font partie du minimum.
- youtube_shorts : Une musique de fond revendiquée bloque partout un Short de plus d'une minute : rester à 60 s au plus.
- Exigences fréquentes : Format 9:16, sous-titres incrustés, durée du brief ; Mention du créateur en légende, copiée mot pour mot ; Mention publicitaire au début du clip ; Musique protégée coupée ou remplacée.
- Refus fréquents : Mention absente ou reformulée ; Mention publicitaire absente ; Durée hors brief ; Musique protégée.
- La plateforme étudiée regroupe « business » et « marque personnelle » : 44 campagnes ouvertes le 14/12/2026. Aucun brief public propre au développement personnel n'a été lu.

**Banc golden proposé :** [David Laroche FR](https://www.youtube.com/watch?v=vYDkzFdcSsY) (fr, nominal) · [David Laroche FR](https://www.youtube.com/watch?v=Q-bEvMfgH0k) (fr, stress) · [Mark Manson](https://www.youtube.com/watch?v=rHyFrkaWspY) (en, nominal) · [Mark Manson](https://www.youtube.com/watch?v=8o4FwiST_Uo) (en, stress)

**Limites des preuves.** Aucune donnée interne : zéro clip de ce type dans la bibliothèque. Tout vient de la pratique (vidéo d'agence, blogs d'outils), d'un échantillon d'agence de 8 posts et d'hypothèses de prudence sur la santé, à faire valider.

### 3. Podcast et interview (deux voix ou plus) — `podcast_interview`

**Préparation : partiel** · preuve de qualité de nos clips : juge automatique seulement · version 0.1.0 (draft)

Une conversation entre un hôte et un ou plusieurs invités, filmée en plan large, en caméras croisées ou déjà montée en multi-caméra. La valeur est dans un échange : une question, une réponse qui surprend, un désaccord, une anecdote. Le défi propre au type est de savoir QUI parle et QUI doit être à l'écran. Les podcasts en français sont une priorité du fondateur.

- **Ce qu'on sait servir aujourd'hui :** Podcasts filmés en plan fixe sur une personne ou en plan large (fit_blur), épisodes de 60 min au plus ; les sources déjà montées en multi-caméra ne sont recadrées qu'une fois par segment.
- **Pourquoi ce niveau :** La parole porte la valeur et le seul entretien noté a donné 7 clips publiables sur 9 au juge, le meilleur score mesuré. Mais le pipeline ne sait ni qui parle, ni suivre les changements de caméra d'une source déjà montée : un centre de recadrage par segment peut viser le vide ou la mauvaise personne. Les épisodes complets dépassent souvent les durées des offres.
- **Bloquant :** Détecter les changements de caméra et recadrer chaque plan sur le visage visible (détecteur de visages sous licence commerciale). (M)
- **À faire ensuite :** Qui parle quand : diarisation fournie par l'ASR ou modèle sous licence commerciale. (M) ; Cadrage sur la personne qui parle et plan à deux visages empilés pour les réactions. (L) ; Épisodes de plus de 60 min : décision d'offre et de crédits, pas seulement technique. (S) ; Fins sur phrase terminée (spec B1). (M)

**Quand choisir ce type.** Indices : Deux voix ou plus pendant une part importante de la vidéo · Un hôte pose des questions, un invité répond · Plateau, micros visibles, plans qui alternent entre les personnes.
- vers `infopreneur_business` : Une seule personne parle presque tout le temps : prendre infopreneur_business ou personal_development selon le sujet.
- vers `news_commentary` : Débat d'actualité à plusieurs, ou propos à attribuer avec rigueur : prendre news_commentary.
- vers `comedy_humor` : Spectacle d'humour sur scène : prendre comedy_humor ; un humoriste invité d'un podcast reste ici.

**Signaux.** speech (forte, lu) · speaker_turn (forte, absent) · scene_change (forte, en partie) · visual (moyenne, en partie) · audio_event (moyenne, absent) · audience_heatmap (faible, lu)

**Brief propre au type.** Un brief de podcast dit qui est mis en avant (invité, hôte, les deux), comment nommer l'émission, et ce qui est exclu : lectures de sponsor, propos de tiers absents, passages hors micro.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `audience` (commun) — Audience visée | oui | text | oui | selection_prompt, editorial_audit, judge, score |
| `show_name` — Nom de l'émission | oui | text | non | post_caption, selection_prompt |
| `featured_speaker` — Qui est mis en avant | oui | enum : guest, host, both, anyone | non | selection_prompt, framing, judge |
| `speaker_names` — Noms des intervenants | non | list | non | asr, judge, post_caption |
| `sponsor_reads` — Lectures de sponsor | non | enum : exclude, allow | non | selection_prompt, judge |

**Grille de sélection** (poids non calibrés, somme 1) : Échange autonome 0,22 (cité) · Réponse qui surprend 0,2 (cité) · Une histoire ou une opinion 0,16 (cité) · Locuteur à l'écran 0,16 (cité) · Conformité au brief 0,14 (cité) · Pic émotionnel 0,12 (hypothèse).

**Exclusions :** Lecture de sponsor (refus, `hors_brief`) ; Renvoi à ce qui précède (refus, `ouverture_sans_contexte`) ; Voix qui se chevauchent (pénalité, `audio`) ; Relance sans valeur (pénalité, `accroche_faible`) ; Réponse coupée (refus, `fin_coupee`).

**Durée :** 20 à 60 s, idéal 35 s ; la pratique irait jusqu'à 90 s (cité). La plateforme de campagnes cite 20 à 60 s pour les podcasts ; un éditeur d'outil recommande 30 à 90 s, au-dessus de notre plafond de 60 s. Notre seul entretien a une médiane de 30 s (13 clips).

**Structures :** Question puis réponse forte (principale) · Anecdote (principale) · Opinion tranchée (secondaire) · Réaction de l'autre (secondaire).

**Accroches :**
- Réplique d'ouverture — phrase d'ouverture, force forte (cité) : « « Le pire conseil qu'on m'ait donné, c'était d'être prudent. » »
- La question de l'hôte — titre écrit, force forte (pratique) : « Pourquoi a-t-il tout arrêté à 34 ans ? »
- Contre-pied de l'invité — phrase d'ouverture, force correcte (pratique) : « « Plus j'ai réussi, moins j'ai travaillé. » »
- Ce qui était en jeu — phrase d'ouverture, force correcte (pratique) : « « J'ai failli perdre la boîte en trois semaines. » »

**Ouverture :**
- La phrase la plus surprenante dans les 2 premières secondes, sans bavardage avant.
- Le visage de celui qui parle est à l'écran dès la première image.
- Pas de présentation de l'émission ni de l'invité dans le clip.

**Fin :**
- Arrêt après la dernière phrase de la réponse, avant que l'hôte ne relance.
- Fin sur une phrase terminée de la personne qui répond.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | locuteur actif (sinon : visage verrouillé, image entière sur fond flouté, deux visages empilés) | à construire |
| Sous-titres | thème `standard_karaoke`, 3 mots par groupe | fait aujourd'hui |
| Titre écrit | oui, 10 mots au plus, de 0,2 à 3 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×2 au plus, un toutes les 6 s, échelle 1,1 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Cible : source déjà montée en multi-caméra, recadrer chaque plan sur le visage visible, plan par plan ; source en plan large, cadrer la personne qui parle, ou empiler les deux visages pour une réaction. Aujourd'hui : un seul visage verrouillé ou fit_blur par segment, sans suivre les changements de caméra.

**Juge :**
- La réponse est-elle terminée avant la relance suivante ? — bloquant, `fin_coupee`, llm_video
- La réponse se comprend-elle sans la question, ou la question est-elle dans le clip ? — bloquant, `ouverture_sans_contexte`, llm_text
- La personne qui parle est-elle visible pendant sa réplique ? — bloquant, `mauvais_locuteur`, llm_video
- Le titre et la légende attribuent-ils le propos à la bonne personne ? — majeur, `attribution`, llm_video
- L'extrait est-il exempt de lecture de sponsor quand le brief les exclut ? — bloquant, `hors_brief`, llm_text
- Noms propres, négations et chiffres sont-ils justes dans les sous-titres ? — majeur, `sous_titres`, llm_video

**Plateformes et campagnes :**
- all_short_form : Un extrait de podcast brut est le cas typique du contenu réutilisé : prévoir un titre écrit, un recadrage et des sous-titres de qualité.
- youtube_shorts : Le contenu réutilisé n'est monétisable que si l'apport est visible, même avec la permission de l'émission ; au-delà d'une minute, une revendication de droits bloque le Short partout.
- Exigences fréquentes : 20 à 60 s le plus souvent ; la durée du brief prime ; Personne qui parle dans le cadre 9:16, gros sous-titres lisibles ; Épisodes fournis uniquement ; Nom de l'émission ou de la marque en légende quand le brief le demande ; Pas de clip des lectures de sponsor.
- Refus fréquents : Mention absente ou reformulée ; Durée hors brief ; Mention publicitaire absente ; Même publication soumise à deux campagnes.
- 32 campagnes podcast et interview ouvertes le 12/11/2026 sur la plateforme étudiée ; une campagne d'exemple payait 1,50 $ les 1 000 vues, ce n'est pas un taux de marché. Les épisodes complets dépassent souvent les 30 ou 60 min autorisées par nos offres.

**Banc golden proposé :** [LEGEND](https://www.youtube.com/watch?v=Bsnf52K8Kg4) (fr, nominal) · [HugoDécrypte - Grands formats](https://www.youtube.com/watch?v=mibOt0yt5Hk) (fr, nominal) · [Thinkerview](https://www.youtube.com/watch?v=DNKpou9EhaQ) (fr, stress) · [The Diary Of A CEO](https://www.youtube.com/watch?v=pz6jhMPA-2w) (en, nominal) · [FLAGRANT](https://www.youtube.com/watch?v=_Jhu2gMnd0g) (en, stress)

**Limites des preuves.** La bibliothèque ne contient qu'un entretien (13 clips), toujours cadré sur un visage ; aucune donnée sur le multi-caméra, le locuteur actif ou les voix qui se chevauchent. Les règles viennent de la plateforme de campagnes (exemples illustratifs) et de documentations d'outils.

### 4. Conférence, keynote, discours — `conference_talk`

**Préparation : partiel** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Un orateur seul, ou un panel, sur scène, souvent filmé en plan large avec des diapositives et un public. Les bons moments sont une idée complète, une démonstration ou une anecdote ; les mauvais sont les remerciements, les transitions de diapositives et les passages qui exigent la diapositive. Le risque propre au type est le droit : beaucoup de captations interdisent les extraits.

- **Ce qu'on sait servir aujourd'hui :** Orateur seul sur un plan serré, idées comprises sans diapositive, droits confirmés par écrit.
- **Pourquoi ce niveau :** Un orateur seul : la parole et le visage verrouillé fonctionnent. Mais un plan large recadré en vertical reste très agrandi, même depuis une source 1080p ; le pipeline ne lit pas les diapositives, coupe le rire ou l'applaudissement 0,4 s après le dernier mot et ne connaît pas les droits, alors que des organisateurs comme TED interdisent les extraits.
- **Bloquant :** Champ « droit d'utiliser la source » obligatoire et avertissement avant le traitement. (S)
- **À faire ensuite :** Suivre l'orateur qui se déplace sur un plan large (détecteur de visage sous licence commerciale, recadrage lissé). (M) ; Choisir entre visage et diapositive, plan par plan, avec une preuve lisible. (M) ; Garder le rire ou l'applaudissement après la chute (fin variable au-delà de 0,4 s). (M)

**Quand choisir ce type.** Indices : Une scène, un pupitre ou un micro-casque, un public · Des diapositives projetées · Une captation d'événement : keynote, salon, remise de diplômes.
- vers `education_tutorial` : Un cours enregistré sans public, écran partagé : prendre education_tutorial.
- vers `podcast_interview` : Une conversation assise à deux, même devant un public : la prendre comme podcast_interview si la scène ne compte pas.

**Signaux.** speech (forte, lu) · on_screen_text (forte, absent) · scene_change (moyenne, en partie) · audio_event (faible, absent)

**Brief propre au type.** Un brief de conférence dit qui est mis en avant, si les diapositives peuvent être montrées, et sur quoi repose le droit de cliper : l'accord de l'organisateur ou de l'orateur, par écrit.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `rights_basis` (commun) — Droit d'utiliser la source | oui | enum | non | form, delivery_report |
| `audience` (commun) — Audience visée | oui | text | oui | selection_prompt, editorial_audit, judge, score |
| `event_name` — Événement | non | text | non | post_caption |
| `speaker_name` — Orateur | oui | text | non | asr, post_caption, judge |
| `slides_policy` — Diapositives | non | enum : avoid_slide_dependent, show_slides_when_needed | non | selection_prompt, framing, judge |

**Grille de sélection** (poids non calibrés, somme 1) : Idée complète 0,26 (cité) · Sans la diapositive 0,2 (hypothèse) · Affirmation d'ouverture 0,18 (pratique) · Présence de l'orateur 0,14 (hypothèse) · Conformité au brief 0,14 (cité) · Réaction du public 0,08 (hypothèse).

**Exclusions :** Remerciements et logistique (refus, `accroche_faible`) ; Diapositive indispensable et illisible (refus, `preuve_illisible`) ; Question de la salle inaudible (pénalité, `ouverture_sans_contexte`) ; Fin coupée (refus, `fin_coupee`).

**Durée :** 20 à 60 s, idéal 40 s ; la pratique irait jusqu'à 90 s (pratique). Un éditeur d'outil recommande 30 à 90 s pour les conférences ; le modèle de brief propose 15 à 60 s. Notre plafond de 60 s coupe le haut de la fourchette ; un discours construit demande souvent plus de 30 s.

**Structures :** Thèse puis justification (principale) · Anecdote de scène (principale) · Démonstration racontée (secondaire) · Longue liste (à éviter).

**Accroches :**
- Contre-pied de l'orateur — phrase d'ouverture, force forte (pratique) : « « La plupart des équipes n'ont pas un problème de code, mais de décisions. » »
- Enjeu énoncé — phrase d'ouverture, force correcte (pratique) : « « Si vous ratez ça, vous le paierez dans deux ans. » »
- Question à la salle — les deux, force correcte (pratique) : « « Qui ici a déjà supprimé une base de production ? » »

**Ouverture :**
- La première phrase est une affirmation autonome, pas « alors, on va parler de… ».
- L'orateur est visible et net dès la première image, pas un plan de salle.
- Aucun remerciement ni plan d'exposé dans les 3 premières secondes.

**Fin :**
- Fin sur une phrase terminée, pas sur le passage à la diapositive suivante.
- Si la salle rit ou applaudit juste après la chute, garder ce temps ; aujourd'hui la fin est coupée 0,4 s après le dernier mot.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté, zone d'écran) | fait aujourd'hui |
| Sous-titres | thème `proof_clean`, 3 mots par groupe | moteur seulement |
| Titre écrit | oui, 8 mots au plus, de 0,2 à 2,8 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,06 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Visage de l'orateur verrouillé sur un plan serré ; fit_blur ou cadrage de la diapositive quand elle porte l'idée. Sur un plan large de scène, le recadrage vertical agrandit beaucoup l'orateur, même depuis une source 1080p.

**Juge :**
- L'idée est-elle conclue avant la transition de diapositive ? — bloquant, `fin_coupee`, llm_video
- Toute diapositive nécessaire est-elle lisible et non masquée par les sous-titres ? — bloquant, `preuve_illisible`, llm_video
- Un inconnu comprend-il sans avoir vu le reste de l'exposé ? — bloquant, `ouverture_sans_contexte`, llm_text
- Le recadrage vertical garde-t-il l'orateur net et dans le cadre ? — majeur, `cadrage`, llm_video

**Plateformes et campagnes :**
- all_short_form : Un extrait d'exposé sans apport est du contenu réutilisé : titre écrit, recadrage et sous-titres de qualité sont le minimum.
- all_short_form : Licence de la captation : TED interdit d'éditer ses talks en extraits et tout usage commercial sans licence ; vérifier la licence de chaque événement avant d'accepter une campagne.
- Exigences fréquentes : Accord écrit de l'organisateur ou de l'orateur ; Nom de l'événement et de l'orateur en légende ; Format 9:16, sous-titres qui ne masquent pas les diapositives.
- Refus fréquents : Diapositive illisible ; Orateur flou après recadrage ; Mention de l'événement absente.
- Aucun brief public de campagne de conférence lu. Le droit de cliper un exposé appartient à l'organisateur ou à l'orateur : c'est une condition d'éligibilité, pas une option.

**Banc golden proposé :** [Stanford](https://www.youtube.com/watch?v=UF8uR6Z6KLc) (en, nominal) · [Google](https://www.youtube.com/watch?v=wYSncx9zLIU) (en, stress) · [Devoxx France](https://www.youtube.com/watch?v=47BlShlc4E8) (fr, nominal) · [Devoxx France](https://www.youtube.com/watch?v=joOgIwRivIA) (fr, nominal)

**Limites des preuves.** Aucun clip de ce type dans la bibliothèque. Les règles viennent d'un blog d'éditeur d'outil (chiffres promotionnels écartés), d'une politique officielle de licence (TED) et de la pratique ; rien n'est mesuré chez nous.

### 5. Éducation et tutoriel — `education_tutorial`

**Préparation : partiel** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Un formateur enseigne une compétence ou un outil, souvent avec un écran partagé (code, logiciel, tableur, diapositives) et une voix. La parole ne suffit pas : un clip utile montre un problème, un geste et un résultat, et l'écran est le contenu.

- **Ce qu'on sait servir aujourd'hui :** Cours face caméra et tutoriels dont l'écran reste lisible en plein cadre (fit_blur), sans lecture du texte à l'écran.
- **Pourquoi ce niveau :** La parole repère les explications, mais ce qui compte est à l'écran : zone utile, texte, résultat. Le pipeline lit quelques images et ne suit ni la zone active ni le curseur. Même depuis une source 1080p, une tranche verticale ne garde que 607 px de large de l'écran : sans recadrage sur la zone active, un écran de code devient souvent illisible.
- **Bloquant :** Détecter la zone active de l'écran (curseur, changements locaux) et la passer au mode screen_focus. (L)
- **À faire ensuite :** Écran en haut et présentateur en dessous quand il apparaît (mise en page à deux zones). (M) ; Lire le texte à l'écran pour vérifier les termes et la lisibilité. (M)

**Quand choisir ce type.** Indices : Un écran partagé occupe l'essentiel de l'image · Des étapes : « ensuite, on clique », « on lance » · Un résultat visible à l'écran : un calcul, un rendu, une sortie de programme.
- vers `infopreneur_business` : Si la personne enseigne face caméra sans écran et pour vendre une offre business : prendre infopreneur_business.
- vers `conference_talk` : Un exposé sur scène avec diapositives : prendre conference_talk.

**Signaux.** speech (forte, lu) · visual (forte, en partie) · on_screen_text (forte, absent) · scene_change (moyenne, en partie)

**Brief propre au type.** Un brief de tutoriel nomme l'outil ou la compétence, le niveau du public et ce qu'un clip doit montrer : un résultat, une astuce ou une erreur évitée.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `goal` (commun) — Objectif | oui | text | oui | selection_prompt, editorial_audit, score |
| `subject_tool` — Outil ou compétence | oui | text | non | asr, selection_prompt, judge |
| `audience_level` — Niveau du public | oui | enum : beginner, intermediate, advanced | non | selection_prompt, editorial_audit |
| `clip_unit` — Un clip montre… | non | enum : one_result, one_trick, one_mistake | non | selection_prompt, editorial_audit |

**Grille de sélection** (poids non calibrés, somme 1) : Problème, geste, résultat 0,28 (pratique) · Écran lisible 0,22 (pratique) · Une seule unité 0,18 (pratique) · Résultat nommé d'abord 0,16 (pratique) · Conformité au brief 0,1 (cité) · Termes exacts 0,06 (pratique).

**Exclusions :** Geste invisible (refus, `cadrage`) ; Étape au milieu (refus, `ouverture_sans_contexte`) ; Attente muette (pénalité, `trop_long`) ; Données privées à l'écran (refus, `donnees_privees`).

**Durée :** 20 à 60 s, idéal 40 s (pratique). Pas de durée universelle : la plus courte qui laisse comprendre la mise en place, le geste et le résultat. Une démonstration complète dépasse souvent 60 s, notre plafond.

**Structures :** Démonstration puis résultat (principale) · Erreur puis correction (principale) · Astuces en liste (secondaire) · Cours condensé (à éviter).

**Accroches :**
- Résultat puis comment — les deux, force forte (pratique) : « Voici comment empêcher les étiquettes du graphique de se chevaucher. »
- L'erreur courante — les deux, force forte (pratique) : « L'erreur qui fait planter votre fichier à chaque ouverture. »
- La fonction méconnue — titre écrit, force correcte (pratique) : « Le raccourci caché dans ce menu. »

**Ouverture :**
- La première phrase nomme le problème ou le résultat.
- L'image d'ouverture montre le problème ou le résultat, pas un menu d'accueil.
- Pas de « dans cette leçon, nous allons voir ».

**Fin :**
- Laisser le résultat visible un instant avant la fin, pour qu'on puisse le regarder.
- Fin sur une phrase terminée.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | zone d'écran (sinon : image entière sur fond flouté, visage verrouillé) | moteur seulement |
| Sous-titres | thème `proof_clean`, 3 mots par groupe | moteur seulement |
| Titre écrit | oui, 8 mots au plus, de 0,2 à 2,8 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,08 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Cadrer la zone utile de l'écran, pas son centre ; écran en haut et présentateur en dessous quand il apparaît. Le mode screen_focus existe dans le moteur de rendu (recadrage centré, ou zone fournie) mais le runner ne le choisit jamais et rien ne détecte la zone active.

**Juge :**
- Le résultat annoncé est-il visible et lisible à l'écran ? — bloquant, `preuve_illisible`, llm_video
- Un débutant peut-il suivre le geste dans le cadre vertical ? — bloquant, `cadrage`, llm_video
- L'étape est-elle terminée avec son résultat ? — bloquant, `fin_coupee`, llm_video
- Commandes, raccourcis et chiffres sont-ils exacts dans les sous-titres ? — majeur, `sous_titres`, llm_video
- Aucune donnée de client ni clé visible ? — bloquant, `donnees_privees`, llm_video

**Plateformes et campagnes :**
- all_short_form : Un extrait de cours sans transformation est du contenu réutilisé ; titre écrit, cadrage de la zone utile et sous-titres corrigés font partie du minimum.
- youtube_shorts : Les Shorts vont jusqu'à 3 minutes : un tutoriel peut dépasser 60 s sur YouTube, notre pipeline non.
- Exigences fréquentes : Format 9:16, sous-titres incrustés ; Mention de l'outil ou de la marque ; Durée du brief.
- Refus fréquents : Écran illisible ; Logo ou interface masqués par les sous-titres ; Mauvais format.
- Aucun brief public de campagne éducative lu ; les rejets typiques viennent d'un guide tiers.

**Banc golden proposé :** [Andrej Karpathy](https://www.youtube.com/watch?v=kCc8FmEb1nY) (en, stress) · [Traversy Media](https://www.youtube.com/watch?v=32M1al-Y6Ag) (en, nominal) · [Bertrand . Tech](https://www.youtube.com/watch?v=aZ-SY0ORaoA) (fr, nominal) · [Apprendre Blender](https://www.youtube.com/watch?v=Mx0Vi7UnTuY) (fr, stress)

**Limites des preuves.** Aucun tutoriel dans la bibliothèque. Les règles viennent de guides d'éditeurs d'outils (CapCut, TechSmith) et de la pratique ; aucun brief public de campagne éducative n'a été lu.

### 6. Humour sur scène et sketchs parlés — `comedy_humor`

**Préparation : partiel** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Stand-up, sketch parlé, chronique d'humour. L'unité de valeur est la blague : une mise en place, une pause, une chute, puis le rire du public. Les mots comptent, mais le rire après la chute fait partie de la blague : le couper donne l'impression qu'elle est tombée à plat.

- **Ce qu'on sait servir aujourd'hui :** Blagues dont la chute est dans les mots, humoriste en plan serré ; le rire du public est coupé 0,4 s après le dernier mot.
- **Pourquoi ce niveau :** La blague parlée est dans le transcript, donc le pipeline trouve des candidats. Mais il ne lit pas le rire et coupe la fin 0,4 s après le dernier mot, ce qui fait tomber la blague à plat ; et un modèle ne sait pas dire si c'est drôle.
- **Bloquant :** Repérer le rire (énergie audio) et finir une à deux secondes après son pic. (M)
- **À faire ensuite :** Relecture humaine des premiers clips : un juge automatique ne dit pas si c'est drôle. (S) ; Limites d'humour et rire gardé : champs absents aujourd'hui. (S)

**Quand choisir ce type.** Indices : Un humoriste sur scène, un public qu'on entend rire · Une suite de blagues ou d'histoires drôles · Spectacle complet ou extrait de festival.
- vers `podcast_interview` : Un humoriste invité d'un podcast : prendre podcast_interview, avec un ton humoristique dans le brief.
- vers `stream_gaming` : Des réactions drôles pendant une partie : prendre stream_gaming.

**Signaux.** speech (forte, lu) · audio_event (forte, absent) · visual (moyenne, en partie) · audience_heatmap (faible, lu)

**Brief propre au type.** Un brief d'humour dit quel humour est permis (grossièreté, politique, religion), s'il faut garder le rire du public, et sur quoi repose le droit de cliper un spectacle.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `rights_basis` (commun) — Droit d'utiliser la source | oui | enum | non | form, delivery_report |
| `humour_limits` — Limites de l'humour | oui | enum : family_safe, mild_profanity, explicit_ok | non | selection_prompt, judge |
| `keep_laughter` — Garder le rire du public | oui | boolean | non | render, judge |
| `show_name` — Spectacle ou tournée | non | text | non | post_caption |

**Grille de sélection** (poids non calibrés, somme 1) : La chute porte 0,3 (pratique) · Sans contexte 0,24 (pratique) · Prémisse tôt 0,16 (pratique) · Rire confirmé 0,12 (pratique) · Conformité au brief 0,12 (cité) · Interprétation 0,06 (hypothèse).

**Exclusions :** Coupé avant le rire (refus, `fin_coupee`) ; Rappel d'une blague précédente (refus, `ouverture_sans_contexte`) ; Blague visuelle (refus, `cadrage`) ; Humour hors limites (refus, `contenu_explicite`).

**Durée :** 15 à 60 s, idéal 25 s (pratique). Un guide d'éditeur dit qu'une blague courte tient en 15 à 30 s et qu'un passage avec développement et rire dure plus. Aucune donnée interne.

**Structures :** Mise en place puis chute (principale) · Histoire drôle (principale) · Échange avec la salle (secondaire).

**Accroches :**
- La prémisse d'abord — phrase d'ouverture, force forte (pratique) : « « Mon père m'a appris à nager en me jetant dans une piscine vide. » »
- Question absurde — phrase d'ouverture, force correcte (hypothèse) : « « Pourquoi les adultes disent-ils « on se voit bientôt » sans y croire ? » »
- Situation que tout le monde connaît — phrase d'ouverture, force correcte (hypothèse) : « « Tu sais, quand tu fais semblant de téléphoner pour éviter un voisin… » »

**Ouverture :**
- Le clip commence sur la première phrase de la mise en place.
- Pas de « bonsoir » ni de présentation de scène dans le clip.

**Fin :**
- Finir une à deux secondes après le pic du rire ; jamais sur le dernier mot.
- Aucune explication ni deuxième blague après la chute.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté) | fait aujourd'hui |
| Sous-titres | thème `reaction_pop`, 2 mots par groupe | moteur seulement |
| Titre écrit | non | fait aujourd'hui |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,08 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Visage verrouillé sur un plan serré ; fit_blur quand l'humoriste bouge beaucoup, car le recadrage est fixe pour tout le segment.

**Juge :**
- Le clip garde-t-il le rire après la chute au lieu de couper sur le dernier mot ? — bloquant, `fin_coupee`, llm_video
- La chute est-elle dans l'extrait avec sa mise en place ? — bloquant, `chute_absente`, llm_video
- La blague se comprend-elle sans le reste du spectacle ? — bloquant, `ouverture_sans_contexte`, llm_text
- Langage et sujet respectent-ils les limites du brief ? — bloquant, `contenu_explicite`, llm_text
- Un relecteur humain trouve-t-il le clip drôle sans contexte ? — majeur, `chute_absente`, human

**Plateformes et campagnes :**
- all_short_form : Un extrait de spectacle republié tel quel est le cas typique du contenu réutilisé sans apport.
- youtube_shorts : Un spectacle sous droits peut être revendiqué ; au-delà d'une minute, la revendication bloque le Short partout.
- Exigences fréquentes : Autorisation écrite de l'humoriste ou de la production ; Mention du spectacle ou de la tournée en légende ; Limites d'humour du brief.
- Refus fréquents : Langage explicite non autorisé ; Sujet sensible hors brief ; Mention manquante ou durée hors brief.
- Aucun brief public de campagne d'humour lu. Les rejets cités viennent d'un guide tiers général.

**Banc golden proposé :** [Jamel TV](https://www.youtube.com/watch?v=AZRZib-wLNo) (fr, nominal) · [Jamel TV](https://www.youtube.com/watch?v=CZz50IW6hI8) (fr, nominal) · [Comedy Central Stand-Up](https://www.youtube.com/watch?v=5S5iZZEtTkg) (en, nominal) · [Comedy Central Stand-Up](https://www.youtube.com/watch?v=qvXva2_FlXg) (en, stress)

**Limites des preuves.** Aucune donnée interne sur l'humour. Les règles viennent de guides d'éditeurs d'outils et d'hypothèses ; seule la règle « garder le rire » s'appuie sur une source explicite.

### 7. Actualité, débat, réaction — `news_commentary`

**Préparation : partiel** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Un présentateur, un chroniqueur ou un plateau commente l'actualité, débat ou réagit à un contenu tiers. Le risque propre au type n'est pas esthétique : un extrait peut déformer une position, présenter une affirmation non vérifiée ou reprendre des images qui appartiennent à d'autres.

- **Ce qu'on sait servir aujourd'hui :** Une émission qui clippe ses propres images (chronique, plateau dont elle détient les droits), sans images de tiers.
- **Pourquoi ce niveau :** La parole est lisible et la méthode de fidélité (négations, réserves) existe déjà dans la méthode éditoriale. Mais le pipeline n'attribue pas les propos, ne repère pas les images de tiers, et la question juridique n'est pas tranchée.
- **Bloquant :** Avis juridique sur le clipping d'actualité et de réaction, en France et aux États-Unis, avant toute vente. (M)
- **À faire ensuite :** Attribuer chaque propos à son locuteur. (M) ; Repérer les images de tiers intégrées. (L)

**Quand choisir ce type.** Indices : Plateau à plusieurs sur un sujet d'actualité · Chronique face caméra avec images d'actualité · Vidéo de réaction à un autre contenu.
- vers `podcast_interview` : Une conversation sur un parcours, sans enjeu d'actualité ni d'attribution sensible : prendre podcast_interview.
- vers `sport_highlights` : Un débat sportif : prendre sport_highlights, qui ajoute la question des images de match.

**Signaux.** speech (forte, lu) · speaker_turn (forte, absent) · visual (moyenne, en partie) · on_screen_text (moyenne, absent)

**Brief propre au type.** Un brief d'actualité fixe la ligne (neutre ou assumée), la politique sur les affirmations et le traitement des images de tiers.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `rights_basis` (commun) — Droit d'utiliser la source | oui | enum | non | form, delivery_report |
| `claims_policy` (commun) — Chiffres et promesses | oui | enum | non | selection_prompt, editorial_audit, judge |
| `editorial_line` — Ligne éditoriale | oui | enum : neutral_excerpt, opinion_ok, balanced_both_sides | non | selection_prompt, editorial_audit, judge |
| `third_party_footage` — Images de tiers | oui | enum : exclude, credit_and_comment | non | selection_prompt, judge |

**Grille de sélection** (poids non calibrés, somme 1) : Position fidèle 0,26 (cité) · Contexte autonome 0,2 (cité) · Position nette 0,2 (hypothèse) · Apport visible 0,14 (cité) · Conformité au brief 0,12 (cité) · Actualité 0,08 (hypothèse).

**Exclusions :** Coupe qui déforme (refus, `sens_deforme`) ; Affirmation non attribuée (refus, `attribution`) ; Images de tiers sans apport (refus, `images_sous_droits`) ; Personne privée ou affaire en cours (refus, `hors_brief`).

**Durée :** 20 à 60 s, idéal 40 s (hypothèse). Aucune source. Une position nuancée demande plus de temps qu'une blague : sous 20 s, on risque de couper les réserves.

**Structures :** Position puis argument (principale) · Question puis réponse (principale) · Réaction commentée (secondaire).

**Accroches :**
- Position à contre-courant — titre écrit, force forte (pratique) : « Selon lui, ce plan ne réduira pas la dette, il la déplacera. »
- Ce que ça change — titre écrit, force forte (pratique) : « Ce que cette règle change sur votre fiche de paie, d'après lui. »
- La question du débat — les deux, force correcte (pratique) : « Peut-on encore réduire la dette sans casser la croissance ? »

**Ouverture :**
- La personne qui parle est identifiable (nom en titre ou à l'écran) dès les premières secondes.
- La première phrase énonce la position ou la question, pas un préambule.

**Fin :**
- L'extrait finit après la réserve ou la nuance que la personne apporte.
- Fin sur une phrase terminée.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté, deux visages empilés) | fait aujourd'hui |
| Sous-titres | thème `proof_clean`, 3 mots par groupe | moteur seulement |
| Titre écrit | oui, 10 mots au plus, de 0,2 à 3 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | aucun | fait aujourd'hui |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Visage verrouillé sur la personne qui parle ; fit_blur pour les plateaux à plusieurs. Le changement de locuteur à l'image n'existe pas.

**Juge :**
- Négations, réserves et chiffres sont-ils intacts par rapport à la source ? — bloquant, `sens_deforme`, llm_text
- Sait-on qui dit quoi ? — bloquant, `attribution`, llm_video
- L'argument est-il conclu avec sa réserve ? — bloquant, `fin_coupee`, llm_video
- Aucune image de tiers hors de ce que le brief couvre ? — bloquant, `images_sous_droits`, llm_video
- Le clip apporte-t-il un commentaire ou un cadrage au-delà du simple relais ? — majeur, `hors_brief`, llm_video

**Plateformes et campagnes :**
- youtube_shorts : Réactions et critiques sont monétisables si la différence est visible ; un simple relais ne l'est pas, même avec permission.
- all_short_form : L'exception de fair use américaine se juge au cas par cas et ne fixe aucune durée sûre ; ailleurs, l'exception de citation est plus étroite. Avis juridique avant de vendre ce type.
- Exigences fréquentes : Respect de la ligne éditoriale du brief ; Attribution du propos à la personne ; Mention publicitaire si le contenu est rémunéré.
- Refus fréquents : Langage ou sujet sensible hors brief ; Contexte supprimé ; Mention publicitaire absente.
- Aucun brief de campagne d'actualité lu. À traiter comme un type à risque juridique avant d'en faire un type de marché.

**Banc golden proposé :** [C dans l'air - France Télévisions](https://www.youtube.com/watch?v=EHGHamgStoU) (fr, stress) · [Mediapart](https://www.youtube.com/watch?v=4ho89tb6sic) (fr, nominal) · [Piers Morgan Uncensored](https://www.youtube.com/watch?v=chMBHcxNC5Q) (en, stress) · [Philip DeFranco](https://www.youtube.com/watch?v=qvuNNaxAHB8) (en, nominal)

**Limites des preuves.** Aucun clip d'actualité en interne ; ni durée, ni accroche, ni brief propres au type n'ont été trouvés, seulement des textes juridiques généraux, qui ne sont pas un avis. Ce playbook est surtout une liste de garde-fous.

### 8. Stream et gaming (Twitch, Kick, rediffusions YouTube) — `stream_gaming`

**Préparation : pas prêt** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Un streamer joue en direct avec une facecam, un chat et parfois des invités, pendant des heures. Les bons moments sont des réactions, des exploits, des échecs drôles ou des échanges avec le chat. Ils sont dans l'image, le son du jeu, les rires et le chat, rarement dans une phrase complète : c'est l'inverse de ce que voit un pipeline piloté par le transcript.

- **Ce qu'on sait servir aujourd'hui :** Aucun. Seule exception : un streamer qui raconte une histoire face caméra, traité comme personal_development.
- **Pourquoi ce niveau :** Quatre blocages cumulés : l'entrée n'accepte que YouTube et Vimeo, les offres limitent les sources à 30 ou 60 min alors qu'une rediffusion dure des heures, les signaux du moment (chat, clips des spectateurs, pics audio, événement de jeu) ne sont pas lus, et la mise en page facecam au-dessus du jeu n'existe pas. La demande, elle, existe.
- **Bloquant :** Accepter les rediffusions de plusieurs heures (YouTube d'abord, Twitch et Kick ensuite) avec un autre modèle de crédits. (L) ; Présélectionner les moments par les clips des spectateurs, le chat et les pics audio, avant tout appel de modèle. (L) ; Repérer la zone facecam une fois par source, découper les deux zones, les empiler ; sous-titres à la jonction. (L)
- **À faire ensuite :** Passe vidéo native avec le son sur les moments présélectionnés. (M)

**Quand choisir ce type.** Indices : Facecam dans un coin de l'image de jeu · Direct de plusieurs heures, rediffusion complète · Chat visible ou mentionné, alertes, invités en vocal.
- vers `podcast_interview` : Un direct sans jeu, en discussion à plusieurs : prendre podcast_interview.
- vers `comedy_humor` : Un humoriste sur scène, même diffusé en direct : prendre comedy_humor.

**Signaux.** speech (moyenne, lu) · chat (forte, absent) · audio_event (forte, absent) · game_event (forte, absent) · visual (forte, en partie)

**Brief propre au type.** Un brief de stream dit quel streamer et quel jeu, ce qu'on garde (réaction, exploit, humour), la mise en page, et ce qui est interdit : musique de tiers, extraits d'un autre streamer, sens déformé.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `music_policy` (commun) — Musique de la source | oui | enum | non | selection_prompt, judge |
| `rights_basis` (commun) — Droit d'utiliser la source | oui | enum | non | form, delivery_report |
| `streamer_name` — Streamer | oui | text | non | post_caption, asr |
| `game_title` — Jeu | oui | text | non | selection_prompt, asr |
| `moment_type` — Type de moment | oui | enum : funny_fail, clutch_play, rage_reaction, chat_interaction, story_time | non | selection_prompt, judge |
| `layout_preference` — Mise en page | non | enum : facecam_top_game_bottom, game_top_facecam_bottom, game_only | non | render, framing |

**Grille de sélection** (poids non calibrés, somme 1) : Pic de réaction 0,26 (pratique) · Situation et chute claires 0,22 (pratique) · Facecam et jeu lisibles 0,16 (pratique) · Signal du public 0,14 (cité) · Conformité au brief 0,12 (cité) · Partageable hors communauté 0,1 (hypothèse).

**Exclusions :** Musique protégée (refus, `musique_protegee`) ; Sens déformé (refus, `sens_deforme`) ; Propos hors règles (refus, `contenu_explicite`) ; Blague interne (pénalité, `ouverture_sans_contexte`).

**Durée :** 15 à 60 s, idéal 30 s (cité). Un clip Twitch dure 5 à 60 s, un clip Kick 10 à 180 s. Aucune durée recommandée chiffrée et fiable n'a été trouvée pour un clip de stream reposté.

**Structures :** Situation puis réaction (principale) · Exploit ou échec (principale) · Histoire racontée (secondaire).

**Accroches :**
- La réaction d'abord — phrase d'ouverture, force forte (pratique) : « Il hurle, puis on voit pourquoi : la porte s'ouvre derrière lui. »
- Défi posé — titre écrit, force forte (pratique) : « S'il perd ce duel, il mange une cuillère de piment. »
- Réplique d'ouverture — phrase d'ouverture, force correcte (hypothèse) : « « Je te jure que je n'ai jamais vu ça de ma vie. » »

**Ouverture :**
- Couper le début pour ouvrir sur l'action ou la réaction, sans attente.
- La première image montre la facecam et le jeu lisibles, ou le jeu seul s'il n'y a pas de facecam utilisable.

**Fin :**
- Arrêt juste après la réaction, avant la reprise du jeu.
- Ne jamais couper de façon à changer le sens des propos du streamer.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | facecam au-dessus du jeu (sinon : image entière sur fond flouté, visage verrouillé) | à construire |
| Sous-titres | thème `reaction_pop`, 2 mots par groupe | moteur seulement |
| Titre écrit | non | fait aujourd'hui |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×2 au plus, un toutes les 6 s, échelle 1,1 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Cible, comme le demande le fondateur : facecam en haut, jeu en bas, découpés séparément (point de départ cité : 1080×640 au-dessus de 1080×1280) ; jeu seul quand il n'y a pas de facecam utilisable. Le moteur de rendu n'a aucune mise en page à deux zones : aujourd'hui, seulement fit_blur ou un visage verrouillé.

**Juge :**
- La réaction ou l'exploit arrive-t-il en entier dans le clip ? — bloquant, `fin_coupee`, llm_video
- Facecam et jeu sont-ils lisibles sur un téléphone, sans bandes noires ? — bloquant, `cadrage`, llm_video
- Aucune musique de tiers audible ? — bloquant, `musique_protegee`, llm_video
- La coupe garde-t-elle le sens des propos ? — bloquant, `sens_deforme`, llm_text
- Un spectateur qui ne connaît pas le jeu comprend-il ? — majeur, `ouverture_sans_contexte`, llm_video

**Plateformes et campagnes :**
- twitch : Un clip Twitch dure au plus 60 s ; l'API renvoie les clips des spectateurs triés par vues. Pouvoir faire un clip ne donne pas le droit de le reposter contre rémunération hors d'une campagne.
- kick : Un clip Kick dure 10 à 180 s.
- all_short_form : Tout ce qui n'appartient ni au streamer ni à la campagne, musique comprise, reste à la charge de celui qui publie ; un extrait sans apport tombe sous les règles de contenu non original.
- Exigences fréquentes : Recadrage 9:16 qui garde la caméra et le jeu ; Sous-titres courts ; Images fournies par la campagne, sous licence pour cette campagne seulement ; Mention du streamer ; Mention publicitaire au début du clip.
- Refus fréquents : Logo masqué par les sous-titres ou mauvais format ; Musique commerciale ajoutée ; Source hors de celles autorisées ; Règle invoquée qui n'est que dans le chat.
- 23 campagnes de streamers ouvertes le 10/12/2026 sur la plateforme étudiée : la demande existe. Certaines fournissent des VOD complètes. Une règle écrite seulement dans le chat ne peut pas servir à refuser un clip.

**Banc golden proposé :** [Gotaga Replay](https://www.youtube.com/watch?v=ehB-xbbO8fo) (fr, nominal) · [Gotaga Replay](https://www.youtube.com/watch?v=9Z2nWDw9_Fk) (fr, nominal) · [Ninja](https://www.youtube.com/watch?v=OwsCtm3HMYc) (en, nominal) · [Ponce Replay](https://www.youtube.com/watch?v=auQtPDVbumw) (fr, stress)

**Limites des preuves.** Aucun clip de stream en interne. Les formats viennent de la plateforme de campagnes, de documentations officielles et de blogs d'outils qui se contredisent sur la mise en page. La détection de moments par le chat repose sur une étude de 2017 sur un seul jeu.

### 9. Lifestyle visuel et vlog — `lifestyle_vlog`

**Préparation : pas prêt** · preuve de qualité de nos clips : juge automatique seulement · version 0.1.0 (draft)

Journal filmé, voyage, routine, défi du quotidien : plusieurs lieux, de la voix off, de la musique et de longs passages sans parole. Les meilleurs moments sont visuels, émotionnels ou drôles, et le transcript n'en voit qu'une partie. C'est la moitié « visuelle » de la priorité « lifestyle et développement personnel » ; la moitié parlée relève de personal_development.

- **Ce qu'on sait servir aujourd'hui :** Aucun pour le vlog visuel. Un vlog où la personne parle face caméra se traite avec personal_development.
- **Pourquoi ce niveau :** Un vlog se gagne sur ce qui n'est pas dit. Le pipeline choisit par le transcript, ne lit ni l'audio ni l'image en continu, et sa seule source vlog (pourtant parlée) a donné 3 clips publiables sur 9. L'échantillon d'agence montre en plus un format gagnant qui n'est pas un extrait mais un montage de rushes courts.
- **Bloquant :** Détecter les moments non parlés (audio et vidéo native avec le son) et caler les bornes sur les scènes. (XL)
- **À faire ensuite :** Si le marché le confirme : produire des montages de rushes courts portés par du texte, ce qui est un autre produit. (XL) ; Brancher la carte audio existante (rires, silences, énergie). (M) ; Bornes de clip quand le transcript a des trous de plusieurs secondes. (M)

**Quand choisir ce type.** Indices : Plusieurs lieux et beaucoup de plans sans parole · Musique, voix off, montage rapide déjà présent dans la source · La valeur est dans ce qu'on voit plus que dans ce qu'on dit.
- vers `personal_development` : Si la personne parle face caméra de sa vie et en tire une leçon : prendre personal_development, qui est servi aujourd'hui.
- vers `stream_gaming` : Si c'est un direct avec un chat : prendre stream_gaming.

**Signaux.** speech (moyenne, lu) · visual (forte, en partie) · audio_event (forte, absent) · scene_change (moyenne, en partie)

**Brief propre au type.** Un vlog se clippe pour une émotion ou un récit : le brief dit lequel, et si la musique et les personnes filmées sont acceptées.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `music_policy` (commun) — Musique de la source | oui | enum | non | selection_prompt, judge |
| `moment_type` — Type de moment recherché | oui | enum : funny, emotional, inspiring, adventure, useful_tip | non | selection_prompt, editorial_audit, judge |
| `source_style` — Style de la source | oui | enum : talks_to_camera, voice_over, music_driven | non | form, selection_prompt |
| `bystander_policy` — Personnes filmées | non | enum : exclude_identifiable_bystanders, cleared_participants_only | non | selection_prompt, judge |

**Grille de sélection** (poids non calibrés, somme 1) : Scène autonome 0,26 (cité) · Pic émotionnel 0,22 (hypothèse) · Intérêt visuel 0,18 (pratique) · Accroche dite ou écrite 0,16 (mesuré) · Conformité au brief 0,1 (cité) · Rythme 0,08 (pratique).

**Exclusions :** Trou sans parole (pénalité, `fin_coupee`) ; Dépend du début du vlog (refus, `ouverture_sans_contexte`) ; Musique de tiers dominante (refus, `musique_protegee`) ; Tiers reconnaissables (refus, `donnees_privees`).

**Durée :** 15 à 60 s, idéal 30 s (mesuré). Aucune durée fiable pour le vlog. Notre seule source vlog (parlée face caméra) a une médiane de 28 s ; les 8 posts d'agence, sur le thème réussite et mode de vie, durent 11 à 19 s.

**Structures :** Scène avec récit (principale) · Montage d'histoire écrite (principale) · Moment fort (secondaire) · Conseils en liste (à éviter).

**Accroches :**
- Défi posé — les deux, force forte (pratique) : « Ici, il fait moins trente et je dois dormir dehors. »
- Personne n'y croyait — titre écrit, force forte (mesuré) : « Il disait qu'il vivrait de ses voyages. On rigolait. »
- Question honnête — phrase d'ouverture, force correcte (pratique) : « Est-ce que j'ai fait une énorme erreur en venant ici ? »

**Ouverture :**
- La première image vaut par elle-même : lieu, action ou visage, jamais un plan d'attente.
- Où l'on est et ce qui se passe se comprend dans les 3 premières secondes, par la parole ou par un titre écrit.

**Fin :**
- Fin sur la résolution de la scène (rire, réponse, résultat), pas au milieu d'un déplacement.
- Si la personne parle, sa dernière phrase est terminée.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | image entière sur fond flouté (sinon : visage verrouillé) | fait aujourd'hui |
| Sous-titres | thème `standard_karaoke`, 3 mots par groupe | fait aujourd'hui |
| Titre écrit | oui, 10 mots au plus, de 0,2 à 3 s | à construire |
| Rythme | resserré | à construire |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,08 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

fit_blur sur les plans larges de paysage ou d'action ; visage verrouillé quand la personne parle à la caméra. Jamais de bandes noires : les versions perdantes de l'échantillon d'agence en avaient.

**Juge :**
- La scène est-elle résolue à la fin du clip ? — bloquant, `fin_coupee`, llm_video
- Un inconnu comprend-il où l'on est et pourquoi ? — bloquant, `ouverture_sans_contexte`, llm_video
- Aucune musique commerciale reconnaissable ne domine quand le brief l'interdit ? — bloquant, `musique_protegee`, llm_video
- Aucun tiers ou mineur reconnaissable sans accord ? — bloquant, `donnees_privees`, llm_video
- La première image donne-t-elle envie de rester ? — majeur, `accroche_faible`, llm_video

**Plateformes et campagnes :**
- all_short_form : Un vlog est un contenu personnel : republié par un tiers sans apport, il tombe sous les règles de contenu non original.
- youtube_shorts : Un Short de plus d'une minute avec une revendication de droits (souvent la musique de fond) est bloqué partout.
- Exigences fréquentes : Mention du créateur en légende, copiée mot pour mot ; 9:16 avec sous-titres ; Musique protégée coupée ou remplacée ; Durée du brief.
- Refus fréquents : Musique commerciale ajoutée ; Mention manquante ; Mauvais format.
- Aucun brief public de campagne de vlog lu. L'échantillon d'agence suggère que, dans cette niche, le format qui gagne peut être un montage de rushes courts porté par du texte : un autre produit que l'extrait d'une vidéo longue.

**Banc golden proposé :** [Mcfly et Carlito](https://www.youtube.com/watch?v=KZPXZ90uYiw) (fr, nominal) · [SQUEEZIE](https://www.youtube.com/watch?v=ZLZcox7Pae4) (fr, stress) · [Amixem](https://www.youtube.com/watch?v=u6FWL6YI1lU) (fr, nominal) · [CaseyNeistat](https://www.youtube.com/watch?v=Gnr2k-VvsCc) (en, expected_failure)

**Limites des preuves.** Une seule source de la bibliothèque (11 clips) s'approche d'un vlog et elle est parlée face caméra : elle ne dit rien d'un vlog visuel. L'échantillon d'agence (8 posts, un compte) porte sur des montages, pas sur des extraits.

### 10. Sport : débriefs, consultants, moments de match — `sport_highlights`

**Préparation : pas prêt** · preuve de qualité de nos clips : aucune · version 0.1.0 (draft)

Deux mondes très différents. La parole (débriefs, plateaux de consultants, interviews d'athlètes) ressemble à une émission de commentaire. Les actions de jeu sont visuelles, sonores et surtout protégées par des droits de diffusion que les ligues défendent de près.

- **Ce qu'on sait servir aujourd'hui :** Aucun pour les actions de jeu. Un débrief parlé sans image de match se traite avec les garde-fous de news_commentary.
- **Pourquoi ce niveau :** Deux problèmes qui s'additionnent : la valeur d'un moment de match est dans l'image et le son, que le pipeline ne lit pas, et les images de match sont protégées. Seuls les débriefs parlés sans images ressemblent à un type commentaire, lui-même partiel.
- **Bloquant :** Accord du détenteur des droits, ou périmètre « parole seule, sans images de match ». (L) ; Détection d'événements de jeu et de pics sonores du stade. (XL)
- **À faire ensuite :** Repérer les images de match dans un débrief pour les écarter. (L)

**Quand choisir ce type.** Indices : Plateau de consultants ou débrief après match · Interview d'athlète ou d'entraîneur · Images de match, tableau de score.
- vers `news_commentary` : Un débat sportif sans aucune image de match se traite avec les garde-fous de news_commentary.
- vers `podcast_interview` : Un athlète invité d'un podcast : prendre podcast_interview.

**Signaux.** speech (moyenne, lu) · game_event (forte, absent) · audio_event (forte, absent) · visual (forte, en partie)

**Brief propre au type.** Un brief de sport établit les droits avant tout : qui détient les images, ce qui est autorisé (parole seule ou images de match), puis le type de moment.

| Champ | Obligatoire | Forme | Stocké aujourd'hui | Lu par |
|---|---|---|---|---|
| `rights_basis` (commun) — Droit d'utiliser la source | oui | enum | non | form, delivery_report |
| `match_footage` — Images de match | oui | enum : excluded, cleared_by_rightsholder | non | selection_prompt, judge |
| `sport_and_competition` — Sport et compétition | oui | text | non | asr, selection_prompt |
| `moment_type` — Type de moment | non | enum : hot_take, tactical_insight, athlete_story, funny_moment | non | selection_prompt |

**Grille de sélection** (poids non calibrés, somme 1) : Droits sûrs 0,24 (cité) · Opinion tranchée 0,24 (hypothèse) · Contexte autonome 0,22 (cité) · Pic émotionnel 0,14 (hypothèse) · Conformité au brief 0,1 (cité) · Fraîcheur 0,06 (hypothèse).

**Exclusions :** Images de match sans accord (refus, `images_sous_droits`) ; Paris ou rumeur (refus, `hors_brief`) ; Action non montrée (refus, `ouverture_sans_contexte`) ; Insultes (refus, `contenu_explicite`).

**Durée :** 12 à 45 s, idéal 25 s (hypothèse). Aucune source fiable. Valeurs de départ prudentes pour une opinion ou un moment bref.

**Structures :** Opinion puis argument (principale) · Récit d'athlète (secondaire) · Action de jeu (à éviter).

**Accroches :**
- Ce que ça change — les deux, force forte (pratique) : « Cette défaite change toute la saison, et voici pourquoi. »
- Opinion à contre-courant — les deux, force forte (pratique) : « Le vrai problème de cette équipe n'est pas l'attaque. »
- Chiffre d'abord — les deux, force correcte (pratique) : « Trois matchs, zéro tir cadré : voici ce qui cloche. »

**Ouverture :**
- Le sujet et l'enjeu sont dits dans les 2 premières secondes.
- La personne qui parle est identifiable dès les premières secondes.

**Fin :**
- Fin sur une phrase terminée qui conclut l'argument.
- Arrêt avant la riposte d'un autre intervenant, sauf si elle fait la chute.

**Montage :**

| Bloc | Préréglage | Aujourd'hui |
|---|---|---|
| Mise en page | visage verrouillé (sinon : image entière sur fond flouté, deux visages empilés) | fait aujourd'hui |
| Sous-titres | thème `reaction_pop`, 2 mots par groupe | moteur seulement |
| Titre écrit | oui, 8 mots au plus, de 0,2 à 2,8 s | à construire |
| Rythme | naturel | fait aujourd'hui |
| Effets | punch_in ×1 au plus, un toutes les 8 s, échelle 1,08 | moteur seulement |
| Transitions | hard_cut, white_dip | fait aujourd'hui |
| Son | musique off, effets sonores off, -14 LUFS | fait aujourd'hui |

Seuls les plateaux et les interviews sont couverts : visage verrouillé ou fit_blur. Aucune mise en page pour des actions de match.

**Juge :**
- Le clip est-il exempt d'images de match non autorisées ? — bloquant, `images_sous_droits`, llm_video
- L'argument est-il conclu ? — bloquant, `fin_coupee`, llm_video
- Sait-on de quel match ou de quel enjeu on parle ? — bloquant, `ouverture_sans_contexte`, llm_text
- Aucune rumeur n'est présentée comme un fait ? — majeur, `hors_brief`, llm_text

**Plateformes et campagnes :**
- all_short_form : Les ligues et diffuseurs surveillent de près leurs images ; les campagnes de sport les plus sûres fournissent des émissions entières à découper, pas des matchs.
- youtube_shorts : Un Short de plus d'une minute visé par une revendication de droits est bloqué partout.
- Exigences fréquentes : Émissions ou épisodes fournis par la campagne ; Mention de l'athlète ou de l'émission ; Mention publicitaire au début du clip.
- Refus fréquents : Images de match sans droits ; Sujet ou langage hors brief.
- Sur la plateforme étudiée, les campagnes de sport avaient un taux médian de 1,50 $ les 1 000 vues le 10/11/2026. Un exemple de 2015 montre des comptes suspendus après des signalements de ligues : la règle reste « pas d'images de match sans accord ».

**Banc golden proposé :** [RMCSport](https://www.youtube.com/watch?v=lK6j4iZ5eFU) (fr, nominal) · [The Overlap](https://www.youtube.com/watch?v=JR8YbYtB5pE) (en, nominal) · [Winamax Sport](https://www.youtube.com/watch?v=QIC9cNL-4qE) (fr, stress) · [Roland-Garros](https://www.youtube.com/watch?v=FRHXltgTDHo) (en, expected_failure)

**Limites des preuves.** Aucune donnée interne. Les règles de droits viennent de la plateforme de campagnes et d'un article de 2015 ; aucune durée, accroche ou brief de sport fiable n'a été trouvé : ce playbook est surtout un avertissement.

<!-- END GENERATED: playbook cards -->
