"use client";

import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import { CreditCard, House, Plus, Target } from "lucide-react";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/translate";
import { cn } from "@/lib/utils";

type NavItem = {
  href: Route;
  label: MessageKey;
  icon: typeof House;
  exact?: boolean;
};

const items: NavItem[] = [
  { href: "/app", label: "nav.home", icon: House, exact: true },
  { href: "/app/campaigns/new", label: "nav.newCampaign", icon: Plus },
  { href: "/app/billing", label: "nav.billing", icon: CreditCard },
] as const;

function isActive(pathname: string, href: string, exact?: boolean) {
  if (exact) return pathname === href;
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppNav({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  const { t } = useI18n();

  return (
    <nav
      className={cn(mobile ? "cf-mobile-nav" : "cf-app-nav")}
      aria-label={t(mobile ? "nav.mobileLabel" : "nav.label")}
    >
      {items.map(({ href, label, icon: Icon, exact }) => (
        <Link
          key={href}
          href={href}
          data-active={isActive(pathname, href, exact)}
        >
          <Icon aria-hidden="true" />
          <span>{t(label)}</span>
        </Link>
      ))}
      {mobile ? (
        <Link
          href={
            (pathname.startsWith("/app/campaigns/") &&
            !pathname.endsWith("/new")
              ? pathname
              : "/app") as Route
          }
          data-active={
            pathname.startsWith("/app/campaigns/") && !pathname.endsWith("/new")
          }
        >
          <Target aria-hidden="true" />
          <span>{t("nav.campaign")}</span>
        </Link>
      ) : null}
    </nav>
  );
}
