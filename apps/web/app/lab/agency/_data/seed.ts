import type { AgencyData } from "@/components/agency/todo";
import type { Campaign, Clip, ClipState, ReviewLink, SourcePreview, Video } from "@/components/agency/types";
import raw from "./clips.json";
import { SHEETS, VIDEO_SECONDS } from "./sheets";

/**
 * Invented agency, clients, videos and quotes. The people in the pictures have
 * nothing to do with them: see public/media/podcast/CREDITS.md.
 */
export const AGENCY = { name: "Studio Perrache", email: "bonjour@studio-perrache.example", credits: 1246, plan: "Pro" };

const MEDIA = "/lab/agency/media/";

const campaign = (
  id: string,
  client: string,
  name: string | null,
  first: string,
  full: string,
  brief: string,
  channel: string,
  activity: string,
): Campaign => ({ id, client, name, contact: { first, full }, brief, channel, activity });

export const CAMPAIGNS: Campaign[] = [
  campaign(
    "arriere-boutique",
    "Arrière-boutique",
    "saison 4",
    "Gaspard",
    "Gaspard Hoarau",
    "Direct et chaleureux, pour des gens qui veulent reprendre un commerce.",
    "Arrière-boutique",
    "ce matin à 9 h 12",
  ),
  campaign(
    "budget-sans-tabou",
    "Budget Sans Tabou",
    null,
    "Anaïs",
    "Anaïs Ferreira",
    "Des chiffres vrais dès la première phrase, sans faire la morale.",
    "Budget Sans Tabou",
    "il y a 40 min",
  ),
  campaign(
    "bo",
    "Bô",
    null,
    "Bô",
    "Bô",
    "Les meilleures vannes du mardi, sans la mise en place.",
    "Bô en vrai",
    "il y a 8 min",
  ),
  campaign(
    "nolwa",
    "Best-of Twitch de Nolwa",
    null,
    "Nolwa",
    "Nolwa Le Dantec",
    "Les réactions à chaud, 30 secondes au plus.",
    "Nolwa",
    "hier à 18 h 40",
  ),
  campaign(
    "itziar",
    "À table avec Itziar",
    null,
    "Itziar",
    "Itziar Etchegaray",
    "Une confidence par clip, et l’eau à la bouche.",
    "À table avec Itziar",
    "hier à 17 h 05",
  ),
  campaign(
    "islande",
    "Islande en van",
    null,
    "Tidiane",
    "Tidiane Kébé",
    "Donner envie de partir, sans cacher la pluie.",
    "Islande en van",
    "hier à 11 h 30",
  ),
  campaign(
    "vandenbro",
    "Maximilien-Alexandre Vandenbro",
    "lancement de la formation « Zéro découvert »",
    "Maximilien-Alexandre",
    "Maximilien-Alexandre Vandenbro",
    "Rassurer d’abord, vendre la formation ensuite.",
    "Zéro découvert",
    "il y a 5 jours",
  ),
];

type Raw = (typeof raw)[number];
const SECONDS: Record<string, number> = {
  "ab-01": 23,
  "ab-02": 24,
  "ab-03": 21,
  "ab-04": 23,
  "ab-05": 20,
  "ab-06": 19,
  "ab-07": 19,
  "ab-08": 19,
  "ab-09": 20,
  "ab-10": 18,
  "ab-11": 20,
  "ab-12": 21,
  "bst-1": 21,
  "bst-2": 19,
  "bst-3": 18,
  "itz-1": 14,
  "itz-2": 15,
  "mav-1": 20,
  "mav-2": 14,
  "mav-3": 17,
};
const toClip = (entry: Raw, state: ClipState, extra: Partial<Clip> = {}): Clip => ({
  id: entry.id,
  campaignId: entry.campaign,
  title: entry.title,
  hook: entry.hook,
  seconds: SECONDS[entry.id] ?? 20,
  video: entry.video,
  at: entry.at,
  source: `https://www.youtube.com/watch?v=${entry.id}&t=${extra.at ?? entry.at}`,
  src: `${MEDIA}${entry.id}.mp4`,
  poster: `${MEDIA}${entry.id}.jpg`,
  state,
  // A clip that only borrows this one's picture has its own words, which the lab does not have.
  said: extra.title ? undefined : entry.text,
  videoSeconds: VIDEO_SECONDS[extra.video ?? entry.video],
  sheet: extra.title ? undefined : SHEETS.find((sheet) => sheet.clip_id === entry.id),
  ...extra,
});
const of = (campaignId: string) => raw.filter((entry) => entry.campaign === campaignId);

/** Clips that exist only as a line: they borrow the picture of another one. */
const extra = (campaignId: string, titles: string[], state: ClipState): Clip[] =>
  titles.map((title, index) => {
    const pool = of(campaignId);
    const model = pool[index % pool.length]!;
    return toClip(model, state, { id: `${campaignId}-x${index}`, title, at: 200 + index * 173 });
  });

/** Twenty-one more episodes, three clips each: enough to see what 75 clips feel like. */
const EPISODES: [string, string, string, string][] = [
  [
    "Épisode 10 : le garage que personne ne voulait",
    "J’ai signé un 1er avril, personne ne m’a cru",
    "Le pont élévateur valait plus que les murs",
    "Trois mois sans me payer",
  ],
  [
    "Épisode 11 : une mercerie, vraiment ?",
    "Les tricoteuses ont 25 ans",
    "Un bouton, c’est une conversation",
    "J’ai gardé les tiroirs de 1962",
  ],
  [
    "Épisode 12 : le bar-tabac du coin de la rue",
    "Ouvrir à 6 h, pour qui ?",
    "Le tabac paie le loyer, le café paie le reste",
    "Ce que les habitués ne te disent jamais en face",
  ],
  [
    "Épisode 13 : deux sœurs et un pressing",
    "On s’est partagé la semaine, pas la caisse",
    "Une robe de mariée oubliée onze ans",
    "Le prix qu’on n’osait pas afficher",
  ],
  [
    "Épisode 14 : la fromagère qui a dit non",
    "J’ai arrêté les soldes",
    "Le client qui négocie tout",
    "Goûter, c’est déjà vendre",
  ],
  [
    "Épisode 15 : reprendre un fonds sans apport",
    "Le banquier a dit non quatre fois",
    "Le bail, ligne par ligne",
    "Ce que j’ai vendu pour acheter",
  ],
  [
    "Épisode 16 : le marchand de vélos qui répare tout",
    "Réparer rapporte plus que vendre",
    "Mon voisin a ouvert la même boutique",
    "Un samedi à dix-sept crevaisons",
  ],
  [
    "Épisode 17 : une boucherie, la nuit",
    "À 4 h, la ville est à nous",
    "Un apprenti m’a sauvé décembre",
    "La vitrine se vide à midi",
  ],
  [
    "Épisode 18 : le stock qui dort à la cave",
    "J’ai compté : 11 000 € de poussière",
    "Vendre moins de choses, vendre plus",
    "Dire non à un fournisseur",
  ],
  [
    "Épisode 19 : la fleuriste du cimetière",
    "On ne vend pas, on écoute",
    "La Toussaint, c’est un tiers de l’année",
    "Le bouquet à 12 € que tout le monde copie",
  ],
  [
    "Épisode 20 : changer d’enseigne",
    "Changer d’enseigne sans perdre personne",
    "J’ai peint la façade en jaune",
    "La lettre que j’ai envoyée aux anciens clients",
  ],
  [
    "Épisode 21 : le magasin de jouets contre internet",
    "Ils essaient ici, ils commandent là-bas. Et alors ?",
    "Le 24 décembre à 18 h 55",
    "La carte de fidélité qui ne sert à rien",
  ],
  [
    "Épisode 22 : une caisse en panne",
    "La caisse tombe en panne un samedi",
    "Pourquoi je note tout sur papier",
    "Quarante tickets écrits à la main",
  ],
  [
    "Épisode 23 : le boulanger qui dort la nuit",
    "J’ai décalé le pain de trois heures",
    "Ma première semaine sans dormir",
    "Personne n’a vu la différence",
  ],
  [
    "Épisode 24 : vendre à ses amis",
    "Mes amis paient plein tarif",
    "Le bon vendeur ne vend pas",
    "L’ardoise, plus jamais",
  ],
  [
    "Épisode 25 : la mairie ferme la rue",
    "Le jour où la mairie a fermé la rue",
    "Quatre mois de travaux, zéro vitrine",
    "On a livré en brouette",
  ],
  [
    "Épisode 26 : le marché du dimanche",
    "Les clients du dimanche matin",
    "Un marché raté, trois leçons",
    "Il pleuvait, j’ai fait mon record",
  ],
  [
    "Épisode 27 : une droguerie qui sent bon",
    "Le savon en vrac a tout changé",
    "Le sac à 30 centimes",
    "Ce que disent les horaires sur ta porte",
  ],
  [
    "Épisode 28 : céder son commerce à un inconnu",
    "J’ai pleuré en rendant les clés",
    "Trois mois derrière le même comptoir",
    "Il a tout changé, et il a bien fait",
  ],
  [
    "Épisode 29 : la comptable qui vend des lampes",
    "Mon tableau tient sur une page",
    "La marge n’est pas un gros mot",
    "J’ouvre quatre jours, je gagne pareil",
  ],
  [
    "Épisode 30 : l’hiver dans une station vide",
    "Huit clients en janvier",
    "J’ai fermé trois semaines, et j’ai respiré",
    "Le chauffage coûte plus que moi",
  ],
];
/** The clips of episodes `from` to `to`, in order. */
const episodes = (from: number, to: number): Clip[] =>
  EPISODES.slice(from - 10, to - 9).flatMap(([video, ...titles], row) =>
    titles.map((title, index) =>
      toClip(shop[(row * 3 + index) % shop.length]!, "new", {
        id: `ab-${from + row}-${index}`,
        title,
        video,
        at: 310 + index * 947 + row * 41,
      }),
    ),
  );

const shop = of("arriere-boutique");
const budget = of("budget-sans-tabou");

const CHANGES: Clip[] = [
  toClip(budget[1]!, "changes", {
    note: { text: "À 0:12, c’est 2 300 € et pas 3 200 €.", when: "il y a 40 min" },
  }),
  toClip(budget[0]!, "changes", {
    note: { text: "Ça coupe avant la fin de ma phrase. Tu peux laisser une seconde de plus ?", when: "il y a 42 min" },
  }),
];
const rest = (): Clip[] => [
  ...CHANGES,
  toClip(budget[2]!, "approved"),
  ...extra(
    "budget-sans-tabou",
    ["Le livret que personne n’ouvre", "Dire son salaire à table", "Négocier sans trembler"],
    "approved",
  ),
  ...of("itziar").map((entry) => toClip(entry, "approved")),
  ...extra(
    "itziar",
    [
      "Le plat raté que tout le monde redemande",
      "Goûter à sept heures du matin",
      "Le couteau de mon père",
      "Un sel, pas trois",
      "Ce que mange un cuisinier le soir",
      "La carte tient sur une page",
    ],
    "approved",
  ),
  ...of("vandenbro").map((entry) => toClip(entry, "sent")),
  ...extra(
    "vandenbro",
    ["Les abonnements qu’on oublie", "Parler d’argent à ses parents", "Le premier mois sans découvert"],
    "sent",
  ),
];
const ISLAND: Clip[] = extra(
  "arriere-boutique",
  ["Trois jours de pluie d’affilée", "Le van ne démarre plus", "Dormir au bord du glacier", "Ce que coûte une semaine"],
  "sent",
).map((clip, index) => ({ ...clip, id: `isl-${index}`, campaignId: "islande", video: "Islande en van, épisode 7" }));

const BLOCKED: Video = {
  id: "v-nolwa",
  campaignId: "nolwa",
  title: "Live du 21 décembre",
  clips: 3,
  status: "blocked",
  reason: "private",
  when: "hier à 18 h 40",
};
const RUNNING: Video = {
  id: "v-bo",
  campaignId: "bo",
  title: "Le mardi de Bô nº 12",
  clips: 3,
  status: "running",
  ready: "10 h 40",
  when: "il y a 8 min",
};
const linkOf = (campaignId: string, clips: Clip[], days: number, when: string): ReviewLink => ({
  id: `l-${campaignId}`,
  campaignId,
  clipIds: clips.filter((clip) => clip.campaignId === campaignId).map((clip) => clip.id),
  days,
  when,
  answered: false,
});

export const SCENES = ["matin", "vide", "premier", "un", "grosse", "charge", "erreur"] as const;
export type Scene = (typeof SCENES)[number];

export function seed(scene: Scene): AgencyData {
  if (scene === "premier") return { campaigns: [], clips: [], videos: [], links: [] };
  const others = rest();
  const fresh = shop.map((entry) => toClip(entry, "new"));
  const base: AgencyData = {
    campaigns: CAMPAIGNS,
    clips: [...fresh, ...others, ...ISLAND],
    videos: [BLOCKED, RUNNING],
    links: [linkOf("vandenbro", others, 5, "envoyés jeudi"), linkOf("islande", ISLAND, 1, "envoyés hier")],
  };
  if (scene === "vide")
    return {
      ...base,
      clips: base.clips
        .filter((clip) => clip.campaignId !== "vandenbro")
        .map((clip) => (clip.state === "sent" ? clip : { ...clip, state: "delivered", note: undefined })),
      videos: [RUNNING],
      links: base.links.slice(1),
    };
  if (scene === "un")
    return {
      ...base,
      clips: [...fresh.map((clip, index): Clip => ({ ...clip, state: index === 3 ? "new" : "delivered" })), ...ISLAND],
      videos: [],
      links: base.links.slice(1),
    };
  if (scene === "grosse") {
    const many = [...episodes(21, 30), ...fresh, ...episodes(10, 20)].map((clip, index): Clip => ({
      ...clip,
      state: index < 30 ? (index % 4 === 2 ? "discarded" : "kept") : "new",
    }));
    return { ...base, clips: [...many, ...others, ...ISLAND] };
  }
  return base;
}

/** What reading a pasted link gives back. The API cannot do it yet. */
export function readLink(url: string): SourcePreview | "invalid" | "private" {
  if (!/^(https?:\/\/)?((www|m)\.)?(youtube\.com\/(watch|live|shorts)|youtu\.be\/)/i.test(url)) return "invalid";
  if (/prive|private/i.test(url)) return "private";
  const known: Record<string, Omit<SourcePreview, "url">> = {
    ab35: {
      title: "Épisode 35 : la fleuriste qui ouvre à 5 h",
      channel: "Arrière-boutique",
      minutes: 48,
      poster: `${MEDIA}src-studio.jpg`,
    },
    ab36: {
      title: "Épisode 36 : fermer sans tout perdre",
      channel: "Arrière-boutique",
      minutes: 53,
      poster: `${MEDIA}src-studio.jpg`,
    },
    bst9: {
      title: "Vivre à deux avec un seul salaire",
      channel: "Budget Sans Tabou",
      minutes: 41,
      poster: `${MEDIA}src-stage.jpg`,
    },
  };
  const key = Object.keys(known).find((entry) => url.includes(entry));
  return key
    ? { url, ...known[key]! }
    : {
        url,
        title: "Ce que personne ne dit sur les pompes à chaleur",
        channel: "Chauffe Marcel",
        minutes: 37,
        poster: `${MEDIA}src-stage.jpg`,
      };
}
