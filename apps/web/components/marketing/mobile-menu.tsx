"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import type { Route } from "next";
import { ArrowUpRight, Menu } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import styles from "./mobile-menu.module.css";

export type MobileMenuLabels = {
  open: string;
  close: string;
  note: string;
  aria: string;
  how: string;
  campaigns: string;
  pricing: string;
  signIn: string;
  start: string;
};

// Defaults for callers that have no localized copy.
const DEFAULT_LABELS: MobileMenuLabels = {
  open: "Open navigation menu",
  close: "Close",
  note: "Your next cut starts here.",
  aria: "Mobile navigation",
  how: "How it works",
  campaigns: "Features",
  pricing: "Pricing",
  signIn: "Sign in",
  start: "Start a campaign",
};

type MobileMenuProps = {
  /** Where the start button leads. */
  startHref: string;
  labels?: MobileMenuLabels;
  /** Home page the in-page anchors belong to ("/" or "/en"). */
  homeHref?: string;
  pricingHref?: string;
  /** Link to the same page in the other language. */
  languageLink?: { href: string; label: string; lang: string };
  /** Replaces the three in-page anchors with explicit links (used once the site has real pages). */
  links?: { href: string; label: string }[];
};

export function MobileMenu({ startHref, labels = DEFAULT_LABELS, homeHref = "/", pricingHref = "/pricing", languageLink, links }: MobileMenuProps) {
  const [open, setOpen] = useState(false);
  const followingLink = useRef(false);
  function follow() { followingLink.current = true; setOpen(false); }
  return (
    <div className={styles.mobileOnly}>
      <Dialog open={open} onOpenChange={(value) => { followingLink.current = false; setOpen(value); }}>
        <DialogTrigger asChild><button type="button" className={styles.trigger} aria-label={labels.open}><Menu aria-hidden="true" /></button></DialogTrigger>
        <DialogContent className={styles.panel} closeLabel={labels.close} onCloseAutoFocus={(event) => { if (followingLink.current) event.preventDefault(); }}>
          <DialogTitle>ClipFactory</DialogTitle>
          <DialogDescription>{labels.note}</DialogDescription>
          <nav aria-label={labels.aria} className={styles.links}>
            {links ? (
              links.map((link) => (
                <Link key={link.href} href={link.href as Route} onClick={follow}>{link.label} <ArrowUpRight aria-hidden="true" /></Link>
              ))
            ) : (
              <>
              <Link href={`${homeHref}#story` as Route} onClick={follow}>{labels.how} <ArrowUpRight aria-hidden="true" /></Link>
              <Link href={`${homeHref}#campaign-v6` as Route} onClick={follow}>{labels.campaigns} <ArrowUpRight aria-hidden="true" /></Link>
              <Link href={pricingHref as Route} onClick={follow}>{labels.pricing} <ArrowUpRight aria-hidden="true" /></Link>
              </>
            )}
            <Link href="/login" onClick={follow}>{labels.signIn} <ArrowUpRight aria-hidden="true" /></Link>
            {languageLink ? (
              <Link href={languageLink.href as Route} hrefLang={languageLink.lang} lang={languageLink.lang} onClick={follow}>{languageLink.label} <ArrowUpRight aria-hidden="true" /></Link>
            ) : null}
          </nav>
          <Link href={startHref as Route} onClick={follow} className={styles.cta}>{labels.start} <ArrowUpRight aria-hidden="true" /></Link>
        </DialogContent>
      </Dialog>
    </div>
  );
}
