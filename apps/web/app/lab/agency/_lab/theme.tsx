"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { APP_THEMES, DEFAULT_THEME, isAppTheme, type AppTheme } from "@/lib/workspace/theme";

const KEY = "agency-lab-theme";

/**
 * Stands in for ThemeRoot, which saves the choice to the account: here,
 * `?theme=encre` switches the theme and this browser remembers it.
 */
export function ThemedRoot({ children }: { children: React.ReactNode }) {
  const params = useSearchParams();
  const asked = APP_THEMES.find((theme) => theme === params.get("theme"));
  const [theme, setTheme] = React.useState<AppTheme>(asked ?? DEFAULT_THEME);
  React.useEffect(() => {
    const saved = localStorage.getItem(KEY);
    const next = asked ?? (isAppTheme(saved) ? saved : DEFAULT_THEME);
    localStorage.setItem(KEY, next);
    setTheme(next);
  }, [asked]);
  return (
    <div data-app="workspace" data-app-theme={theme} lang="fr">
      {children}
    </div>
  );
}
