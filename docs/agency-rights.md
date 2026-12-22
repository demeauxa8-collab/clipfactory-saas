# Droits dans une agence

> Qui peut faire quoi sur le travail d'une agence. `apps/api/tests/agency/test_rights.py` lit le tableau et teste **chaque case** : pour changer une règle, changer la case et le code ensemble.

## La règle

- **Dans une campagne d'agence**, seul compte le rôle actuel dans l'agence, jamais qui a lancé la vidéo. Les membres voient donc les vidéos et les clips de leurs collègues.
- **Partout ailleurs** (espace personnel, compte solo), chacun n'ouvre que ce qu'il a lancé lui-même, comme avant les agences. Un membre qui travaille dans son espace personnel n'y expose rien à l'agence.

## Qui peut faire quoi

| Qui | Voir | Commenter | Valider | Télécharger | Lancer une vidéo | Supprimer | Inviter |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Propriétaire (`owner`) | oui | oui | oui | oui | oui | oui | oui |
| Administrateur (`admin`) | oui | oui | oui | oui | oui | oui | oui, sauf un administrateur |
| Membre (`editor`) | oui | oui | oui | oui | oui | oui | non |
| Lecteur (`viewer`) | oui | oui | non | non | non | non | non |
| Relecteur externe, par lien | oui | oui | oui | oui, si le lien l'autorise | non | non | non |
| Membre retiré | non | non | non | non | non | non | non |
| Compte solo, chez l'agence | non | non | non | non | non | non | non |
| Compte solo, chez lui | oui | oui | oui | oui | oui | oui | non |

## Ce que recouvre chaque colonne

| Action | Concrètement |
| --- | --- |
| Voir | La liste des clips et des vidéos (en cours et ratées comprises), le détail, la lecture, les avis de l'équipe et du client. Le relecteur externe voit les clips de son lien, sauf ceux que l'agence a écartés. |
| Commenter | Un avis (bon ou mauvais) et une note par personne et par clip. Le relecteur externe commente avec sa décision. |
| Valider | Changer le statut d'un clip, seul ou en lot. La décision du relecteur externe est enregistrée et visible par l'équipe ; elle ne change pas le statut, c'est un membre qui l'applique. |
| Télécharger | Le fichier d'un clip, ou un export ZIP. |
| Lancer une vidéo | Une vidéo ou une série, dans n'importe quelle campagne de l'agence. |
| Supprimer | Écarter un clip (il quitte les liens des clients et peut être repris), retirer un lien de relecture, archiver un client, supprimer un kit de marque. |
| Inviter | Envoyer une invitation, voir la liste avec son historique, la renvoyer, l'annuler. Un administrateur ne touche pas à l'invitation d'un autre administrateur. Un espace personnel n'a qu'un propriétaire : on n'y invite personne. |

**Personne n'efface pour de bon** une campagne, une vidéo ou un clip d'agence, pas même le propriétaire : aucune route ne le fait et la base refuse l'accès direct.

## Cas particuliers

- **Membre retiré.** Il perd tout à la seconde, y compris les vidéos qu'il a lui-même lancées et payées ; elles restent à l'agence. Une vidéo qu'il avait mise en file est refusée au démarrage, sans débit ; une vidéo déjà en cours se termine pour l'agence. Un lien de lecture ou de téléchargement déjà ouvert reste valable jusqu'à son expiration, 10 minutes au plus.
- **Invitations.** Annuler ou renvoyer coupe l'ancien lien tout de suite. Une adresse n'a qu'une invitation ouverte à la fois, sinon un second lien resterait valable. Une invitation meurt aussi avec les droits de celui qui l'a envoyée ; quelqu'un d'autre peut la renvoyer. ClipFactory n'envoie pas d'e-mail : « renvoyer » donne un nouveau lien à transmettre.
- **Liens de relecture.** Ils appartiennent à l'agence : le départ de celui qui les a créés ne les coupe pas, un membre peut les retirer.
- **Qui paie.** Celui qui lance la vidéo : son abonnement, ses limites, ses crédits, son essai gratuit. Le plan du propriétaire ne sert pas à lancer. La facturation par agence viendra plus tard.
- **Téléchargement et essai gratuit.** Un clip fait pendant un essai gratuit se regarde mais ne se télécharge pas (402 `upgrade_required`), sauf si un propriétaire de l'agence a un abonnement actif : c'est alors le plan de l'agence qui ouvre le fichier, pour les membres comme pour le client.
- **Rôle trop bas** : 403 `role_required`. **Pas membre, ou plus membre** : 404, comme si le clip n'existait pas ; 422 `campaign_not_found` pour lancer une vidéo.

## Où la règle est écrite

- `public.work_role(utilisateur, auteur, campagne)` donne le rôle d'une personne sur une vidéo ou un clip. L'API et le worker posent tous la question à cette fonction.
- Les pages web lisent aussi les tables en direct : les politiques RLS des campagnes, vidéos, séries et clips suivent la même règle. Les avis des collègues ne passent que par l'API (`GET /library/clips/{id}`), pour qu'une page ne prenne pas le vote d'un autre pour le sien.
