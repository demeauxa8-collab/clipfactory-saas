"use client";

import * as React from "react";
import { usePathname } from "next/navigation";
import { flushSync } from "react-dom";
import { ThemeWelcome } from "@/components/workspace/theme-welcome";
import { apiFetch } from "@/lib/api";
import {
  BROWSER_BAR,
  DEFAULT_THEME,
  THEME_COOKIE,
  writeThemeCookie,
  type AppTheme,
  type ResolvedTheme,
} from "@/lib/workspace/theme";

const ONE_YEAR = 60 * 60 * 24 * 365;

/** Where a choice was made; the API records it with the theme. */
type Source = "shown" | "first_run" | "dismissed" | "menu";

const ThemeContext = React.createContext<{
  theme: AppTheme;
  /** Colours only: `save` is what remembers. */
  show: (theme: AppTheme) => void;
  /** False when the account did not take it: the choice then lives in this browser. */
  save: (theme: AppTheme, source: Source) => Promise<boolean>;
} | null>(null);

export function useTheme() {
  const theme = React.useContext(ThemeContext);
  if (!theme) throw new Error("useTheme must be used inside ThemeRoot");
  return theme;
}

/** Cross-fades the whole screen, so every colour changes together and nothing moves. */
function fade(update: () => void) {
  const root = document.documentElement;
  root.dataset.themeSwitching = "";
  const done = () => delete root.dataset.themeSwitching;
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (still || !document.startViewTransition) {
    flushSync(update);
    requestAnimationFrame(() => requestAnimationFrame(done));
    return;
  }
  const transition = document.startViewTransition(() => flushSync(update));
  // Picking another theme meanwhile skips this one: expected, not an error.
  transition.ready.catch(() => undefined);
  transition.finished.then(done, done);
}

export function ThemeRoot({
  initial,
  owner,
  lang,
  children,
}: {
  initial: ResolvedTheme;
  owner: string;
  lang: string;
  children: React.ReactNode;
}) {
  const [theme, setTheme] = React.useState(initial.theme);
  const [asking, setAsking] = React.useState(initial.ask);
  const latest = React.useRef(initial.theme);
  // Coming back from a payment is not the moment.
  const pathname = usePathname();
  const welcome = asking && pathname !== "/app/billing";

  const remember = React.useCallback(
    (next: AppTheme, pending: boolean) => {
      const secure = window.location.protocol === "https:" ? "; secure" : "";
      const value = writeThemeCookie(owner, { theme: next, pending });
      document.cookie = `${THEME_COOKIE}=${value}; path=/; max-age=${ONE_YEAR}; samesite=lax${secure}`;
    },
    [owner],
  );

  const save = React.useCallback(
    async (next: AppTheme, source: Source) => {
      latest.current = next;
      remember(next, true);
      try {
        await apiFetch("/me/theme", { method: "PUT", json: { theme: next, source }, keepalive: true });
        // A later choice may still be on its way.
        if (latest.current === next) remember(next, false);
        return true;
      } catch {
        return false;
      }
    },
    [remember],
  );

  const show = React.useCallback((next: AppTheme) => fade(() => setTheme(next)), []);

  React.useEffect(() => {
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", BROWSER_BAR[theme]);
  }, [theme]);

  const started = React.useRef(false);
  React.useEffect(() => {
    if (started.current) return;
    if (initial.ask && !welcome) return;
    started.current = true;
    if (initial.pending) void save(initial.theme, "menu");
    else if (initial.known) remember(initial.theme, false);
    // Asked once per account, whatever the answer: the API keeps an existing choice.
    if (initial.ask)
      void apiFetch("/me/theme", { method: "PUT", json: { theme: DEFAULT_THEME, source: "shown" } }).catch(
        () => undefined,
      );
  }, [initial, welcome, remember, save]);

  const value = React.useMemo(() => ({ theme, show, save }), [theme, show, save]);

  return (
    <ThemeContext.Provider value={value}>
      <div data-app="workspace" data-app-theme={theme} lang={lang}>
        {welcome ? (
          <ThemeWelcome
            onDone={(chosen) => {
              const next = chosen ?? DEFAULT_THEME;
              void save(next, chosen ? "first_run" : "dismissed");
              fade(() => {
                setTheme(next);
                setAsking(false);
              });
            }}
          />
        ) : null}
        {children}
      </div>
    </ThemeContext.Provider>
  );
}
