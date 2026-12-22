import type { Metadata } from "next";
import Link from "next/link";
import type { Route } from "next";
import { LabFrame } from "./agency/_lab/frame";

export const metadata: Metadata = { title: "Labo agence", robots: { index: false, follow: false } };

const SCREENS: { title: string; links: [name: string, detail: string, href: string][] }[] = [
  {
    title: "Côté agence",
    links: [
      ["Un matin ordinaire", "5 choses à faire, 2 qui avancent seules", "/lab/agency?scene=matin"],
      ["Tout est à jour", "rien à faire, 3 campagnes en route", "/lab/agency?scene=vide"],
      ["Première visite", "pas encore de campagne", "/lab/agency?scene=premier"],
      ["Une seule chose à faire", "un seul clip à trier", "/lab/agency?scene=un"],
      ["Une grosse campagne", "75 clips", "/lab/agency?scene=grosse"],
      ["La liste se charge", "attente", "/lab/agency?scene=charge"],
      ["La liste ne se charge pas", "erreur et nouvel essai", "/lab/agency?scene=erreur"],
    ],
  },
  {
    title: "Côté client",
    links: [
      ["Le lien reçu", "6 clips à valider, sans compte", "/lab/review/vandenbro"],
      ["La connexion coupe", "la première réponse ne part pas", "/lab/review/vandenbro?panne=1"],
      ["Le lien a expiré", "14 jours passés", "/lab/review/vandenbro?expire=1"],
    ],
  },
  {
    title: "Couleurs",
    links: [
      ["Salle de montage", "par défaut", "/lab/agency?theme=montage"],
      ["Encre", "clair", "/lab/agency?theme=encre"],
      ["Bleu de la marque", "clair", "/lab/agency?theme=bleu"],
      ["Pétrole", "clair", "/lab/agency?theme=petrole"],
    ],
  },
];

const LINKS: [url: string, result: string][] = [
  ["https://youtu.be/ab35", "une chaîne déjà connue"],
  ["https://youtu.be/marcel", "une chaîne inconnue, donc un nouveau client"],
  ["https://youtu.be/prive", "une vidéo privée"],
];

/** The way in: every state of the prototype, one click away. */
export default function LabIndex() {
  return (
    <LabFrame>
      <main className="mx-auto min-h-dvh max-w-[720px] px-4 py-12">
        <h1 className="text-[24px] font-semibold tracking-[-0.02em]">Labo agence</h1>
        <p className="mt-1 text-[15px] text-muted-foreground">
          Tout est inventé et rien n’est envoyé. Tes gestes restent dans ce navigateur, jusqu’à la prochaine scène
          ouverte ici.
        </p>
        {SCREENS.map(({ title, links }) => (
          <section key={title} className="mt-8">
            <h2 className="text-[15px] font-semibold">{title}</h2>
            <ul className="mt-2 divide-y divide-border border-y border-border">
              {links.map(([name, detail, href]) => (
                <li key={href}>
                  <Link
                    href={href as Route}
                    className="flex min-h-11 flex-wrap items-center gap-x-3 py-2 text-[15px] outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <span className="font-medium">{name}</span>
                    <span className="text-[14px] text-muted-foreground">{detail}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
        <section className="mt-8">
          <h2 className="text-[15px] font-semibold">À coller dans « Clipper une vidéo »</h2>
          <dl className="mt-2 divide-y divide-border border-y border-border text-[14px]">
            {LINKS.map(([url, result]) => (
              <div key={url} className="flex flex-wrap gap-x-3 py-2.5">
                <dt className="font-medium select-all">{url}</dt>
                <dd className="text-muted-foreground">{result}</dd>
              </div>
            ))}
          </dl>
        </section>
      </main>
    </LabFrame>
  );
}
