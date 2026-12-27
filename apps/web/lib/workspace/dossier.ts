// What was found about a video, and what its owner put right. The worker writes
// jobs.dossier once; the owner's changes are kept beside it (jobs.dossier_by_owner),
// field by field, and theirs is what the page shows.

export type FactSource = "video" | "page" | "owner";
export type DossierFact = {
  says: string;
  /** Said in the video, written on its page, confirmed by its owner, or read at this address. */
  source: FactSource | string;
};
export type PersonRole = "host" | "guest" | "other";
export type DossierPerson = {
  name: string;
  role: PersonRole;
  /** What the map of the video calls them. Sent back as it came. */
  voice: string;
  known_for: string;
  facts: DossierFact[];
};
export type Dossier = {
  people: DossierPerson[];
  /** The names the texts on the picture lead with. */
  stars: string[];
  audience: string;
  works: DossierFact[];
  words: string[];
  avoid: string[];
};

/** Limits of the API (apps/api/app/schemas.py, DossierChanges). */
export const LIMITS = {
  people: 5,
  stars: 2,
  name: 60,
  knownFor: 90,
  facts: 5,
  audience: 400,
  words: 12,
  word: 40,
  avoid: 8,
  line: 260,
} as const;

/** Fields the owner can put right. One that is left out stays as it was. */
export type DossierChanges = Partial<{
  people: Array<Omit<DossierPerson, "facts"> & { facts: Array<{ says: string }> }>;
  stars: string[];
  audience: string;
  words: string[];
  avoid: string[];
}>;

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown): string => (typeof value === "string" ? value.trim() : "");
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const texts = (value: unknown): string[] => list(value).map(text).filter(Boolean);

const readFacts = (value: unknown): DossierFact[] =>
  list(value)
    .filter(isObject)
    // What the owner sends back has no source: it is theirs.
    .map((fact) => ({ says: text(fact.says), source: text(fact.source) || "owner" }))
    .filter((fact) => fact.says);

const readPeople = (value: unknown): DossierPerson[] =>
  list(value)
    .filter(isObject)
    .map((person) => ({
      name: text(person.name),
      role: person.role === "host" || person.role === "guest" ? (person.role as PersonRole) : "other",
      voice: text(person.voice),
      known_for: text(person.known_for),
      facts: readFacts(person.facts),
    }))
    .filter((person) => person.name);

/** Nothing here may break on a missing field. Null when nothing was found, or not yet. */
export function readDossier(found: unknown, byOwner: unknown): Dossier | null {
  if (!isObject(found)) return null;
  const kept = { ...found, ...(isObject(byOwner) ? byOwner : {}) };
  const people = readPeople(kept.people);
  return {
    people,
    // A name put forward belongs to somebody of the video: renamed or removed, it goes.
    stars: texts(kept.stars).filter((star) => people.some((person) => person.name === star)),
    audience: text(kept.audience),
    works: readFacts(kept.works),
    words: texts(kept.words),
    avoid: texts(kept.avoid),
  };
}

/** The people as the API takes them back: whole, without the source of each fact. */
export const sendPeople = (people: DossierPerson[]): NonNullable<DossierChanges["people"]> =>
  people.map((person) => ({ ...person, facts: person.facts.map(({ says }) => ({ says })) }));

/** "ozap.com" for the address of a page, null for a source that is not one. */
export function siteOf(source: string): string | null {
  if (!/^https?:\/\//.test(source) || !URL.canParse(source)) return null;
  return new URL(source).hostname.replace(/^www\./, "");
}
