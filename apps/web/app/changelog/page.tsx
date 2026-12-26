import type { Metadata } from "next";

import kit from "@/components/site/page-kit.module.css";
import { SitePage } from "@/components/site/site-chrome";
import { fillPage, siteFacts } from "@/content/fill";
import { pageMetadata } from "@/lib/page-metadata";

export const metadata: Metadata = pageMetadata("fr", "/changelog", {
  title: "Ce qui a changé",
  description: "Les changements de ClipFactory, du plus récent au plus ancien : versions, styles de sous-titres, prix.",
});

const ENTRIES = [
  {
    date: "Décembre 2026",
    title: "Les prix se comptent en clips",
    body: [
      "Starter : {{starterClips}} clips par mois pour {{starterPrice}}.",
      "Un clip est décompté une fois livré, et ses deux versions comptent pour un seul.",
      "Un essai gratuit, sans carte bancaire.",
    ],
  },
  {
    date: "Décembre 2026",
    title: "Deux versions, trois styles",
    body: [
      "Chaque clip est monté deux fois : la même histoire, deux débuts, deux textes. Tu gardes celui que tu préfères.",
      "Trois styles de sous-titres : Brut, Étiquettes et Surligné.",
      "La fiche de la vidéo se remplit toute seule, après une recherche sur les invités.",
    ],
  },
  {
    date: "Mai 2026",
    title: "Des montages en plusieurs moments",
    body: [
      "Un clip peut relier deux passages éloignés de la vidéo : la question au début, la réponse bien plus loin.",
      "Chaque phrase est retrouvée dans la transcription avant d’être coupée.",
    ],
  },
];

export default function ChangelogPage() {
  const entries = fillPage(ENTRIES, siteFacts("fr"), "fr");
  return (
    <SitePage locale="fr">
      <header className={kit.hero}>
        <h1 className={kit.h1}>Ce qui a changé.</h1>
      </header>
      <section className={kit.section}>
        <ol className={kit.chapters}>
          {entries.map((entry) => (
            <li key={entry.title} className={kit.chapter}>
              <p className={kit.chapterIndex}>{entry.date}</p>
              <h2 className={kit.chapterTitle}>{entry.title}</h2>
              <ul className={kit.points} style={{ marginTop: 0 }}>
                {entry.body.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      </section>
    </SitePage>
  );
}
