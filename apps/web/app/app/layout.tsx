import Link from "next/link";
import { redirect } from "next/navigation";
import { LogOut } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AppNav } from "@/components/product/app-nav";
import { ProductBrand } from "@/components/product/product-primitives";
import { I18nProvider } from "@/lib/i18n/client";
import { getI18n } from "@/lib/i18n/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const supabase = await createSupabaseServerClient();
  // Auth and balance in parallel: the balance is read under the caller's RLS,
  // so it is only rendered once the user is confirmed below.
  const [
    {
      data: { user },
    },
    { data: balanceRow },
    { locale, t },
  ] = await Promise.all([
    supabase.auth.getUser(),
    supabase.from("credit_balances").select("balance").maybeSingle(),
    getI18n(),
  ]);
  if (!user) redirect("/login");

  const balance =
    typeof balanceRow?.balance === "number" ? balanceRow.balance : 0;

  return (
    <I18nProvider locale={locale}>
      <div className="cf-app" lang={locale}>
        <header className="cf-app-chrome">
          <div className="cf-app-chrome__inner">
            <ProductBrand href="/app" label={t("chrome.homeLabel")} />
            <AppNav />
            <div className="cf-app-chrome__actions">
              <Link
                className="cf-credit-chip"
                href="/app/billing"
                aria-label={t("common.creditsAvailable", { count: balance })}
              >
                {t("common.credits", { count: balance })}
              </Link>
              <form action="/auth/signout" method="post">
                <Button
                  type="submit"
                  variant="ghost"
                  size="sm"
                  aria-label={t("chrome.signOut")}
                >
                  <LogOut aria-hidden="true" />
                  <span className="cf-signout-label">{t("chrome.signOut")}</span>
                </Button>
              </form>
            </div>
          </div>
        </header>
        <main id="main-content">{children}</main>
        <AppNav mobile />
      </div>
    </I18nProvider>
  );
}
