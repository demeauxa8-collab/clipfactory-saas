import type { Metadata } from "next";

import article from "@/components/site/article-page.module.css";
import { GuideRows } from "@/components/site/article-page";
import kit from "@/components/site/page-kit.module.css";
import { SitePage } from "@/components/site/site-chrome";
import { GUIDES_ROUTE, SITE_ROUTES } from "@/content/pages";

export const metadata: Metadata = { title: "Page introuvable" };

const WAYS_OUT = [
  { href: SITE_ROUTES.home.fr, title: "L’accueil", text: "Ce que fait ClipFactory, avec un exemple." },
  { href: SITE_ROUTES.pricing.fr, title: "Les tarifs", text: "Le nombre de clips par mois, et ce qui compte pour un clip." },
  { href: GUIDES_ROUTE.fr, title: "Les guides", text: "Couper, recadrer, écrire un brief." },
  { href: SITE_ROUTES.home.en, title: "In English", text: "This page does not exist. The English site starts here." },
];

export default function NotFound() {
  return (
    <SitePage locale="fr">
      <header className={kit.hero}>
        <h1 className={kit.h1}>Cette page n’existe pas.</h1>
        <p className={kit.lead}>L’adresse a changé, ou il manque une lettre. Voilà où aller.</p>
      </header>
      <section className={`${kit.section} ${article.next}`}>
        <GuideRows items={WAYS_OUT} />
      </section>
    </SitePage>
  );
}
