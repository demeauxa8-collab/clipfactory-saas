"use client";

import * as React from "react";
import { XIcon } from "lucide-react";
import { ThemePicker } from "@/components/workspace/theme-picker";
import { useTheme } from "@/components/workspace/theme-root";
import { Button } from "@/components/workspace/ui/button";
import { useI18n } from "@/lib/i18n/client";
import type { AppTheme } from "@/lib/workspace/theme";

/**
 * The first visit, once per account: one question, already answered. The page
 * behind is ready, so leaving is instant. Without JavaScript nothing could
 * close it: it is not shown at all.
 */
export function ThemeWelcome({ onDone }: { onDone: (theme: AppTheme | null) => void }) {
  const { t } = useI18n();
  const { theme, show } = useTheme();
  const ref = React.useRef<HTMLFormElement>(null);
  const done = React.useRef(onDone);
  React.useEffect(() => {
    done.current = onDone;
  });

  React.useEffect(() => {
    // The rest of the page waits behind: out of reach of Tab and screen readers.
    const behind = [...(ref.current?.parentElement?.children ?? [])].filter((element) => element !== ref.current);
    for (const element of behind) element.setAttribute("inert", "");
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) done.current(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      for (const element of behind) element.removeAttribute("inert");
    };
  }, []);

  return (
    <form
      ref={ref}
      data-first-run
      role="dialog"
      aria-modal="true"
      aria-labelledby="theme-welcome"
      aria-describedby="theme-welcome-lead"
      onSubmit={(event) => {
        event.preventDefault();
        onDone(theme);
      }}
      className="fixed inset-0 z-50 flex flex-col bg-background text-foreground"
    >
      <noscript>
        <style>{"[data-first-run]{display:none!important}:root:has([data-first-run]){overflow:auto!important}"}</style>
      </noscript>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* Wide enough for real previews, never so wide that the button leaves the screen. */}
        <div className="mx-auto flex min-h-full w-[min(100%,960px,calc((100dvh-340px)*1.6+64px))] min-w-[min(100%,560px)] flex-col justify-center px-6 py-8 max-md:justify-start max-md:px-4 max-md:pt-6 max-md:pb-4">
          <h1 id="theme-welcome" className="pr-12 text-[24px] leading-tight font-semibold tracking-[-0.02em]">
            {t("ws.theme.title")}
          </h1>
          <p id="theme-welcome-lead" className="mt-1 mb-6 text-[15px] leading-relaxed text-muted-foreground max-md:mb-4">
            {t("ws.theme.lead")}
          </p>
          <ThemePicker value={theme} onChange={show} labelledBy="theme-welcome" autoFocus notes className="gap-x-6 gap-y-5" />
          <Button type="submit" size="lg" className="mt-8 w-full max-w-[320px] self-center max-md:hidden">
            {t("ws.theme.enter")}
          </Button>
        </div>
      </div>
      <div className="border-t border-border bg-surface p-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:hidden">
        <Button type="submit" size="lg" className="w-full">
          {t("ws.theme.enter")}
        </Button>
      </div>
      <Button
        variant="ghost"
        size="icon"
        className="absolute top-4 right-4"
        aria-label={t("ws.theme.close")}
        title={t("ws.theme.close")}
        onClick={() => onDone(null)}
        type="button"
      >
        <XIcon aria-hidden="true" />
      </Button>
    </form>
  );
}
