import type { Angle, EditSheet, Form, Lesson } from "@/components/agency/sheet";

/**
 * Invented editing sheets, in the shape of the loop contract: what the editor
 * would have written for each clip of the Arrière-boutique campaign.
 */
export const ANGLES: Angle[] = [
  { id: "a1", label: "A1", tension: "ce que personne ne dit avant de signer" },
  { id: "a2", label: "A2", tension: "le petit geste qui fait revenir les gens" },
  { id: "a3", label: "A3", tension: "le chiffre qui change tout le calcul" },
  { id: "a4", label: "A4", tension: "l’erreur qu’on referait quand même" },
];

export const FORMS: Form[] = [
  { id: "retournement", what: "Une idée reçue, retournée à la fin" },
  { id: "chiffre", what: "Un chiffre d’abord, l’explication ensuite" },
  { id: "aveu", what: "Un aveu, puis la règle qu’il en tire" },
  { id: "portrait", what: "Une personne, un détail, la chute" },
  { id: "conseil", what: "Une peur, puis ce qui s’est vraiment passé" },
];

/** Seconds of each long video: places its clips on the line of the episode. */
export const VIDEO_SECONDS: Record<string, number> = {
  "Épisode 31 : reprendre une boulangerie à 26 ans": 2880,
  "Épisode 32 : une épicerie dans un village de 900 habitants": 3060,
  "Épisode 33 : la librairie qui ferme le lundi": 2640,
  "Épisode 34 : mon père, la quincaillerie et moi": 3300,
};

const sheet = (
  clip_id: string,
  angle: string,
  form: string,
  sends_to: string,
  kept: string,
  dropped: [title: string, form: string, because: string][],
  cut: [seconds: number, pictures: number, longest: number],
  fix?: [leaves_at_s: number, because: string, fixed: string],
): EditSheet => ({
  clip_id,
  angle_ids: [angle],
  form,
  sends_to,
  ideas: [
    { title: kept, form, dropped_because: null },
    ...dropped.map(([title, other, dropped_because]) => ({ title, form: other, dropped_because })),
  ],
  seconds: cut[0],
  pictures: cut[1],
  longest_picture_s: cut[2],
  watched: fix
    ? [
        { round: 1, leaves_at_s: fix[0], because: fix[1], fixed: fix[2] },
        { round: 2, leaves_at_s: null, because: null, fixed: null },
      ]
    : [{ round: 1, leaves_at_s: null, because: null, fixed: null }],
});

export const SHEETS: EditSheet[] = [
  sheet(
    "ab-01",
    "a1",
    "retournement",
    "un ami qui rêve de reprendre un commerce",
    "Il croyait acheter un four",
    [
      ["Les trois erreurs de mon premier mois", "liste", "une liste ouvre déjà un autre clip de ce lot"],
      ["Le samedi des croissants", "portrait", "ne se comprend pas sans le reste de l’épisode"],
    ],
    [23, 9, 3.1],
    [7.5, "la même image depuis 4 s", "un plan sur l’animatrice quand les trois clientes arrivent"],
  ),
  sheet(
    "ab-02",
    "a4",
    "aveu",
    "l’ami avec qui on veut monter une affaire",
    "Une seule dispute, trois mois",
    [
      ["Faut-il embaucher ses amis ?", "question", "la question ouvre déjà la moitié des clips du sujet"],
      ["La règle du vendredi", "conseil", "la règle arrive trop tard pour ouvrir dessus"],
    ],
    [24, 8, 3.4],
    [5, "on ne sait pas encore qui est cet ami", "la phrase « mon premier salarié, c’était mon meilleur ami » remise en tête"],
  ),
  sheet(
    "ab-03",
    "a1",
    "chiffre",
    "quelqu’un qui ouvre sa boutique au printemps",
    "Les clients comptés sur une main",
    [
      ["Trois mois de loyer de côté", "conseil", "le conseil seul ne donne pas envie de rester"],
      ["Ce qu’on ne dit pas sur l’ouverture", "liste", "trop proche du clip 1"],
    ],
    [21, 7, 3.6],
  ),
  sheet(
    "ab-04",
    "a3",
    "chiffre",
    "le commerçant qui trouve son loyer trop cher",
    "1 400 € pour être vu de la rue",
    [
      ["La vitrine du jeudi soir", "portrait", "le chiffre accroche mieux que la vitrine"],
      ["Je n’ai plus jamais acheté une annonce", "aveu", "gardée pour la dernière phrase"],
    ],
    [23, 8, 3.9],
    [9, "un plan large sans personne qui parle", "resserré sur elle dès la deuxième phrase"],
  ),
  sheet(
    "ab-05",
    "a3",
    "conseil",
    "quelqu’un qui croit son village trop petit",
    "Personne ne viendra",
    [
      ["Des colis au fromage", "portrait", "l’image arrive trop tard dans le passage"],
      ["900 habitants, une route", "chiffre", "gardée pour le titre"],
    ],
    [20, 8, 2.9],
  ),
  sheet(
    "ab-06",
    "a3",
    "conseil",
    "un commerçant qui n’affiche pas ses prix",
    "La peur d’écrire le prix",
    [
      ["Surtout les choses chères", "retournement", "gardée pour la fin"],
      ["Ce que les clients imaginent", "question", "la réponse vient dans une autre partie de l’épisode"],
    ],
    [19, 6, 3.8],
  ),
  sheet(
    "ab-07",
    "a4",
    "retournement",
    "un indépendant qui ne ferme jamais",
    "Fermé le lundi, et gagné plus",
    [
      ["Les commandes des écoles", "chiffre", "le chiffre exact n’est pas dit à l’antenne"],
      ["Fermer n’est pas s’arrêter", "conseil", "gardée pour la dernière phrase"],
    ],
    [19, 7, 3.2],
  ),
  sheet(
    "ab-08",
    "a2",
    "portrait",
    "quelqu’un qui ne compte que ceux qui paient",
    "La dame au manteau vert",
    [
      ["Sept clients sur dix", "chiffre", "le chiffre arrive mieux après le portrait"],
      ["Le café offert", "aveu", "gardée pour la fin"],
    ],
    [19, 9, 2.6],
    [6, "on ne voit pas de qui elle parle", "un plan sur la table des livres quand elle dit « elle regarde »"],
  ),
  sheet(
    "ab-09",
    "a4",
    "aveu",
    "un commerçant qui vient de lire un mauvais avis",
    "Deux semaines sans dormir pour une étoile",
    [
      ["Les dix réponses méchantes", "liste", "il ne les lit pas à l’antenne"],
      ["Je vous garde une chaise", "portrait", "gardée pour le milieu du clip"],
    ],
    [20, 7, 3.5],
  ),
  sheet(
    "ab-10",
    "a2",
    "portrait",
    "quelqu’un qui reprend l’affaire de ses parents",
    "Le carnet sans un chiffre",
    [
      ["Quarante ans de caisse", "chiffre", "gardée pour le titre"],
      ["Ce que mon père ne m’a pas dit", "question", "promet une dispute que l’épisode ne raconte pas"],
    ],
    [18, 6, 3.7],
  ),
  sheet(
    "ab-11",
    "a2",
    "retournement",
    "un commerçant qui ne jure que par le samedi",
    "Le samedi fait la semaine, le mardi fait les clients",
    [
      ["Le nom du chien", "portrait", "trop court pour tenir seul"],
      ["Une fois sur quatre", "chiffre", "gardée pour le milieu du clip"],
    ],
    [20, 8, 3.0],
    [11, "deux phrases presque pareilles à la suite", "la deuxième retirée"],
  ),
  sheet(
    "ab-12",
    "a2",
    "chiffre",
    "quelqu’un qui refuse les petites ventes",
    "Douze centimes",
    [
      ["Mon associé avait raison", "aveu", "l’associé n’est pas présenté avant"],
      ["Six ans de clients", "chiffre", "gardée pour la fin"],
    ],
    [21, 8, 3.3],
  ),
];

/** What the campaign already learnt from this agency's verdicts. */
export const LESSONS: Record<string, Lesson[]> = {
  "arriere-boutique": [
    {
      reason: "fin_coupee",
      clips: 3,
      since: "le mois dernier",
      now: "chaque clip finit sur une phrase entière, avec une demi-seconde de silence",
    },
    {
      reason: "ouverture_sans_contexte",
      clips: 2,
      since: "le mois dernier",
      now: "la première phrase dit de qui on parle",
    },
  ],
};
