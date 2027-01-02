import Link from "next/link";
import type { Route } from "next";
import { Button } from "@/components/workspace/ui/button";
import { LINK_PATH } from "@/lib/auth/link";
import { Rich } from "@/lib/i18n/rich";
import { getI18n } from "@/lib/i18n/server";
import { createSupabaseServerClient } from "@/lib/supabase/server";

/** The account this browser is already in. The middleware has just asked, and would have said that nobody answers. */
async function signedInAs(): Promise<string | null> {
  if (!process.env.NEXT_PUBLIC_SUPABASE_URL) return null;
  const supabase = await createSupabaseServerClient();
  const { data } = await supabase.auth.getUser();
  return data.user?.email ?? null;
}

/** A sign-in link opened in a browser that did not ask for it. A plain form: it works before, or without, any script. */
export async function LinkOpened({ next }: { next: string }) {
  const [{ t }, email] = await Promise.all([getI18n(), signedInAs()]);
  const then = new URLSearchParams({ next });
  return (
    <>
      <h1 className="text-[24px] leading-tight font-semibold tracking-[-0.02em] text-balance">{t("login.opened.title")}</h1>
      <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground">
        {email ? (
          <Rich
            text={t("login.opened.already")}
            parts={{ email: <strong className="font-medium [overflow-wrap:anywhere] text-foreground">{email}</strong> }}
          />
        ) : (
          t("login.opened.body")
        )}
      </p>
      <form action={`${LINK_PATH}?${then}`} method="post" className="mt-6">
        <Button type="submit" size="lg" className="w-full">
          {t("login.opened.go")}
        </Button>
      </form>
      <Button asChild variant="ghost" size="lg" className="mt-2 w-full">
        {email ? (
          <Link href="/app">{t("login.opened.stay")}</Link>
        ) : (
          <Link href={`/login?${then}` as Route}>{t("login.opened.notMe")}</Link>
        )}
      </Button>
    </>
  );
}
