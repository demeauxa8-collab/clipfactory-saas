"use client";

import * as React from "react";
import { PaletteIcon } from "lucide-react";
import { ThemePicker } from "@/components/workspace/theme-picker";
import { useTheme } from "@/components/workspace/theme-root";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/workspace/ui/dialog";
import { useI18n } from "@/lib/i18n/client";
import type { AppTheme } from "@/lib/workspace/theme";

/** Arrow keys walk through the themes: only the one they stop on is worth keeping. */
const SETTLE_MS = 500;

/** The same choice, from the account corner of the menu. */
export function ThemeMenu({ className }: { className: string }) {
  const { t } = useI18n();
  const { theme, show, save } = useTheme();
  const [failed, setFailed] = React.useState(false);
  const waiting = React.useRef<{ theme: AppTheme; timer: number } | null>(null);

  const settle = React.useCallback(() => {
    const next = waiting.current;
    if (!next) return;
    waiting.current = null;
    window.clearTimeout(next.timer);
    void save(next.theme, "menu").then((saved) => setFailed(!saved));
  }, [save]);
  React.useEffect(() => settle, [settle]);

  return (
    <Dialog onOpenChange={(open) => (open ? setFailed(false) : settle())}>
      <DialogTrigger className={className}>
        <PaletteIcon aria-hidden="true" className="size-4 text-muted-foreground" />
        <span>{t("ws.theme.menu")}</span>
        <span className="ml-auto text-[12px] whitespace-nowrap text-muted-foreground">{t(`ws.theme.names.${theme}`)}</span>
      </DialogTrigger>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle id="theme-menu">{t("ws.theme.menu")}</DialogTitle>
        <DialogDescription className="mt-1 mb-4">{t("ws.theme.menuLead")}</DialogDescription>
        <ThemePicker
          value={theme}
          labelledBy="theme-menu"
          onChange={(next) => {
            show(next);
            if (waiting.current) window.clearTimeout(waiting.current.timer);
            waiting.current = { theme: next, timer: window.setTimeout(settle, SETTLE_MS) };
          }}
        />
        <p role="status" className="text-[13px] text-destructive [&:not(:empty)]:mt-4">
          {failed ? t("ws.theme.saveFailed") : null}
        </p>
      </DialogContent>
    </Dialog>
  );
}
