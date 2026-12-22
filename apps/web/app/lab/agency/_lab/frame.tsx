import { Suspense } from "react";
import localFont from "next/font/local";
import { I18nProvider } from "@/lib/i18n/client";
import { LabAgency } from "./store";
import { ThemedRoot } from "./theme";
import "@/components/agency/agency.css";

const workspaceFont = localFont({
  src: "../../../app/fonts/schibsted-grotesk-latin-wght-normal.woff2",
  weight: "400 900",
  display: "swap",
});

/** What the app layout gives its pages: the font, the tokens, the words, and the data. */
export function LabFrame({ children }: { children: React.ReactNode }) {
  return (
    <I18nProvider locale="fr">
      <style>{`:root{--font-workspace:${workspaceFont.style.fontFamily}}`}</style>
      <Suspense>
        <ThemedRoot>
          <LabAgency>{children}</LabAgency>
        </ThemedRoot>
      </Suspense>
    </I18nProvider>
  );
}
