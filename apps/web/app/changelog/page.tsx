import type { Metadata } from "next";

import kit from "@/components/site/page-kit.module.css";
import { SitePage } from "@/components/site/site-chrome";
import changelog from "@/content/changelog.fr.json";
import { fillPage, siteFacts } from "@/content/fill";
import { pageMetadata } from "@/lib/page-metadata";

const { meta, entries } = fillPage(changelog, siteFacts("fr"), "fr");

export const metadata: Metadata = pageMetadata("fr", "/changelog", meta);

export default function ChangelogPage() {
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
