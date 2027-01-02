// Who sells ClipFactory, in one place.
//
// The seller is not decided yet (a private individual or a company). Every
// identity field the legal pages need lives here, set to `null`. A `null` value
// is rendered on the page as a visible "[À COMPLÉTER : …]" marker, so nothing
// can be published by accident with a missing identity.
//
// To go live: fill the values below, nothing else. Do not copy these values
// anywhere else (the repository is public: use only what the law makes public
// — a company's registered details, or the address a private publisher is
// allowed to disclose — and ask a lawyer before filling in a home address).

import { SITE } from "@/lib/site";

export type IdentityKey =
  | "publisherName"
  | "legalForm"
  | "shareCapital"
  | "address"
  | "registration"
  | "vatNumber"
  | "publicationDirector"
  | "phone"
  | "email"
  | "vercelAddress"
  | "supabaseAddress"
  | "processingLocation"
  | "mediatorName"
  | "mediatorAddress"
  | "mediatorWebsite"
  | "retentionSources"
  | "retentionClips"
  | "retentionAccount"
  | "unusedClips";

/** The same words for every reader, or one text per language. */
type Said = string | Record<"fr" | "en", string>;

export const LEGAL_IDENTITY: Record<IdentityKey, Said | null> = {
  /** Company name, or first and last name of the individual seller. */
  publisherName: null,
  /** SAS, SASU, EURL, micro-entreprise, particulier… */
  legalForm: null,
  /** Companies only (e.g. « 1 000 € »). Leave null for an individual. */
  shareCapital: null,
  /** Registered office (company) or the postal address the publisher may disclose. */
  address: null,
  /** SIRET and, if any, RCS city (e.g. « SIRET 123 456 789 00012 — RCS Paris »). */
  registration: null,
  /** Intra-community VAT number, or the VAT exemption mention (e.g. « TVA non applicable, art. 293 B du CGI »). */
  vatNumber: null,
  /** Name of the publication director (the individual, or the company's legal representative). */
  publicationDirector: null,
  /** Phone number. Required for companies; a private publisher may rely on the host instead. */
  phone: null,
  /** Seller contact e-mail. Left null: the pages fall back to SITE.contactEmail. */
  email: null,
  /** Registered address of Vercel, the web host. Copy it from vercel.com/legal. */
  vercelAddress: "440 N Barranca Avenue #4133, Covina, CA 91723, USA",
  /** Registered address of Supabase, the database host. Copy it from supabase.com/terms. */
  supabaseAddress: "65 Chulia Street #38-02/03, OCBC Centre, Singapore 049513",
  /** Where the server that processes the videos is: the country, written to follow « situé » and "located". */
  processingLocation: { fr: "en France", en: "in France" },
  /** Consumer mediator — mandatory for B2C sales (art. L. 612-1 Code de la consommation). */
  mediatorName: null,
  mediatorAddress: null,
  mediatorWebsite: null,
  /** What the worker does (pipeline/retention.py, and corrections.py for the passages), then what the seller commits to: nothing deletes
   *  a clip or a closed account by itself, they go by hand when somebody asks. */
  retentionSources: {
    fr: "Effacées de notre serveur dès que le traitement est terminé, réussi ou non. Seuls les passages utilisés dans tes clips sont gardés 30 jours, pour que tu puisses y corriger un mot. La transcription et les notes de montage sont gardées avec tes clips",
    en: "Deleted from our server as soon as processing ends, whether it worked or not. Only the passages used in your clips are kept, for 30 days, so that you can put a word right. The transcript and the editing notes are kept with your clips",
  },
  retentionClips: { fr: "Tant que ton compte est ouvert", en: "As long as your account is open" },
  retentionAccount: { fr: "un mois au plus", en: "one month at most" },
  /** What happens to the clips left at the end of a paid month (« restent sur le compte »).
   *  The product keeps them; the terms used to say they were lost. */
  unusedClips: { fr: "ils restent sur le compte", en: "they stay on the account" },
};

export type Locale = "fr" | "en";

const LABELS: Record<IdentityKey, Record<Locale, string>> = {
  publisherName: { fr: "nom ou raison sociale de l’éditeur", en: "seller name or company name" },
  legalForm: { fr: "forme juridique", en: "legal form" },
  shareCapital: { fr: "capital social", en: "share capital" },
  address: { fr: "adresse de l’éditeur", en: "seller address" },
  registration: { fr: "numéro SIRET / RCS", en: "SIRET / RCS number" },
  vatNumber: { fr: "numéro de TVA ou mention d’exonération", en: "VAT number or exemption mention" },
  publicationDirector: { fr: "directeur de la publication", en: "publication director" },
  phone: { fr: "numéro de téléphone", en: "phone number" },
  email: { fr: "e-mail de contact", en: "contact e-mail" },
  vercelAddress: { fr: "adresse de Vercel", en: "Vercel address" },
  supabaseAddress: { fr: "adresse de Supabase", en: "Supabase address" },
  processingLocation: { fr: "lieu du serveur de traitement des vidéos", en: "location of the video processing server" },
  mediatorName: { fr: "nom du médiateur de la consommation", en: "consumer mediator name" },
  mediatorAddress: { fr: "adresse postale du médiateur", en: "mediator postal address" },
  mediatorWebsite: { fr: "site du médiateur", en: "mediator website" },
  retentionSources: { fr: "durée de conservation des vidéos sources", en: "source video retention period" },
  retentionClips: { fr: "durée de conservation des clips", en: "clip retention period" },
  retentionAccount: { fr: "durée de conservation du compte après clôture", en: "account retention period after closure" },
  unusedClips: { fr: "ce que deviennent les clips non utilisés", en: "what happens to unused clips" },
};

export const IDENTITY_KEYS = Object.keys(LEGAL_IDENTITY) as IdentityKey[];

export function isIdentityKey(key: string): key is IdentityKey {
  return Object.prototype.hasOwnProperty.call(LEGAL_IDENTITY, key);
}

export type IdentityValue =
  | { filled: true; value: string }
  | { filled: false; marker: string };

/** The value to print for a field, or the visible marker when it is not set. */
export function identityValue(key: IdentityKey, locale: Locale): IdentityValue {
  const own = LEGAL_IDENTITY[key] ?? (key === "email" ? SITE.contactEmail : null);
  const value = typeof own === "string" ? own : own?.[locale];
  if (value) return { filled: true, value };
  const prefix = locale === "fr" ? "À COMPLÉTER" : "TO COMPLETE";
  const colon = locale === "fr" ? " :" : ":";
  return { filled: false, marker: `[${prefix}${colon} ${LABELS[key][locale]}]` };
}
