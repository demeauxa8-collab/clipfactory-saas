"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { PaletteIcon } from "lucide-react";
import { navItem } from "@/components/agency/shell";
import { ThemePicker } from "@/components/workspace/theme-picker";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/workspace/ui/dialog";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";
import { APP_THEMES, DEFAULT_THEME, isAppTheme, type AppTheme } from "@/lib/workspace/theme";

const KEY = "agency-lab-theme";
const LabTheme = React.createContext<{ theme: AppTheme; pick: (theme: AppTheme) => void }>({
  theme: DEFAULT_THEME,
  pick: () => undefined,
});

/**
 * Stands in for ThemeRoot, which saves the choice to the account: here,
 * `?theme=encre` or the menu switches the theme and this browser remembers it.
 */
export function ThemedRoot({ children }: { children: React.ReactNode }) {
  const params = useSearchParams();
  const asked = APP_THEMES.find((theme) => theme === params.get("theme"));
  const [theme, setTheme] = React.useState<AppTheme>(asked ?? DEFAULT_THEME);
  const pick = React.useCallback((next: AppTheme) => {
    localStorage.setItem(KEY, next);
    setTheme(next);
  }, []);
  React.useEffect(() => {
    const saved = localStorage.getItem(KEY);
    pick(asked ?? (isAppTheme(saved) ? saved : DEFAULT_THEME));
  }, [asked, pick]);
  return (
    <LabTheme.Provider value={{ theme, pick }}>
      <div data-app="workspace" data-app-theme={theme} lang="fr">
        {children}
      </div>
    </LabTheme.Provider>
  );
}

/** The workspace's own ThemeMenu, without the account behind it. */
export function LabThemeMenu() {
  const { t } = useI18n();
  const { theme, pick } = React.useContext(LabTheme);
  return (
    <Dialog>
      <DialogTrigger className={cn(navItem, "mt-0.5")}>
        <PaletteIcon aria-hidden="true" className="size-4 text-muted-foreground" />
        <span>{t("ws.theme.menu")}</span>
        <span className="ml-auto text-[12px] whitespace-nowrap text-muted-foreground">
          {t(`ws.theme.names.${theme}`)}
        </span>
      </DialogTrigger>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle id="lab-theme">{t("ws.theme.menu")}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">{t("ws.theme.menuLead")}</DialogDescription>
        <ThemePicker value={theme} labelledBy="lab-theme" onChange={pick} />
      </DialogContent>
    </Dialog>
  );
}
