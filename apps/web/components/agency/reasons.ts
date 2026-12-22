/**
 * Why a clip is set aside. The codes are the closed list of playbooks/reasons.yaml,
 * shared with the judge and the editor; the words are the ones an agency says out
 * loud. The order follows the clip, from its first second to its last, then the
 * picture, then the brief. It never changes, so a hand learns "E, 3".
 */
export const REASON_CODES = [
  "accroche_faible",
  "ouverture_sans_contexte",
  "fin_coupee",
  "chute_absente",
  "cadrage",
  "sous_titres",
  "hors_brief",
  "trop_long",
  "trop_court",
  "audio",
  "promesse_non_tenue",
  "sens_deforme",
  "mauvais_locuteur",
  "attribution",
  "preuve_illisible",
  "contenu_explicite",
  "musique_protegee",
  "images_sous_droits",
  "donnees_privees",
  "autre",
] as const;
export type ReasonCode = (typeof REASON_CODES)[number];

type Words = { fr: string; en: string };

export const REASON_WORDS: Record<ReasonCode, Words> = {
  accroche_faible: { fr: "Le début n’accroche pas", en: "The start does not hook" },
  ouverture_sans_contexte: { fr: "On ne comprend pas le début", en: "The start makes no sense alone" },
  fin_coupee: { fr: "La fin est coupée", en: "The end is cut off" },
  chute_absente: { fr: "Il manque la chute", en: "The payoff is missing" },
  cadrage: { fr: "Mal cadré", en: "Badly framed" },
  sous_titres: { fr: "Sous-titres faux", en: "Wrong captions" },
  hors_brief: { fr: "Pas pour ce client", en: "Not for this client" },
  trop_long: { fr: "Trop long", en: "Too long" },
  trop_court: { fr: "Trop court", en: "Too short" },
  audio: { fr: "Son mauvais", en: "Bad sound" },
  promesse_non_tenue: { fr: "Le titre promet trop", en: "The title overpromises" },
  sens_deforme: { fr: "Ça déforme ce qui est dit", en: "It twists what was said" },
  mauvais_locuteur: { fr: "On voit celui qui écoute", en: "Shows the listener, not the speaker" },
  attribution: { fr: "On ne sait pas qui parle", en: "Unclear who is speaking" },
  preuve_illisible: { fr: "On ne lit pas ce qui est montré", en: "What is shown cannot be read" },
  contenu_explicite: { fr: "Trop cru", en: "Too explicit" },
  musique_protegee: { fr: "Musique pas libre", en: "Music not cleared" },
  images_sous_droits: { fr: "Images pas libres", en: "Footage not cleared" },
  donnees_privees: { fr: "Une info privée à l’écran", en: "Private information on screen" },
  autre: { fr: "Autre chose", en: "Something else" },
};

/** The seven a hand reaches first: keys 1 to 7. Key 8 opens the others. */
export const FIRST_REASONS = REASON_CODES.slice(0, 7);
export const MORE_REASONS = REASON_CODES.slice(7);

export const reasonLabel = (code: ReasonCode, locale: keyof Words = "fr") => REASON_WORDS[code][locale];
/** Inside a sentence: "Écarté : la fin est coupée". */
export const reasonInline = (code: ReasonCode, locale: keyof Words = "fr") => {
  const label = reasonLabel(code, locale);
  return label.charAt(0).toLocaleLowerCase(locale) + label.slice(1);
};
