"use client";

import * as React from "react";
import { CheckIcon, CircleCheckIcon, PlusIcon } from "lucide-react";
import { ProductMark } from "@/components/product/product-primitives";
import { useI18n } from "@/lib/i18n/client";
import { APP_THEMES, DEFAULT_THEME, type AppTheme } from "@/lib/workspace/theme";
import { cn } from "@/lib/utils";

/**
 * Four pictures of the workspace, each in its own colours, as one group of
 * radio buttons: arrows move the choice, and the choice is the answer.
 */
export function ThemePicker({
  value,
  onChange,
  labelledBy,
  autoFocus = false,
  notes = false,
  className,
}: {
  value: AppTheme;
  onChange: (theme: AppTheme) => void;
  labelledBy: string;
  autoFocus?: boolean;
  /** One line under each name. */
  notes?: boolean;
  className?: string;
}) {
  const { t } = useI18n();
  const name = React.useId();
  return (
    <div role="radiogroup" aria-labelledby={labelledBy} className={cn("grid grid-cols-2 gap-4 max-md:gap-3", className)}>
      {APP_THEMES.map((theme) => {
        const recommended = theme === DEFAULT_THEME;
        return (
          <label key={theme} className="group block min-w-0 cursor-pointer select-none">
            <input
              type="radio"
              name={name}
              value={theme}
              checked={value === theme}
              autoFocus={autoFocus && value === theme}
              onChange={() => onChange(theme)}
              aria-describedby={notes ? `${name}-${theme}` : undefined}
              className="peer sr-only"
            />
            <span
              className="block overflow-hidden rounded-xl border border-input ring-offset-background transition-[border-color] duration-150 group-hover:border-foreground peer-checked:border-primary peer-checked:ring-2 peer-checked:ring-primary peer-focus-visible:ring-offset-3"
            >
              <Preview theme={theme} />
            </span>
            <span className="mt-2 flex items-start gap-2 max-md:gap-1.5">
              <span
                aria-hidden="true"
                className={cn(
                  "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border",
                  value === theme ? "border-primary bg-primary text-primary-foreground" : "border-input",
                )}
              >
                {value === theme ? <CheckIcon className="size-3" strokeWidth={3} /> : null}
              </span>
              <span className="min-w-0 text-[14px] leading-snug">
                <span className="font-medium">{t(`ws.theme.names.${theme}`)}</span>
                {notes ? (
                  <span id={`${name}-${theme}`} className="block text-[13px] text-muted-foreground">
                    {t(`ws.theme.notes.${theme}`)}
                    {recommended ? ` ${t("ws.theme.recommended")}` : null}
                  </span>
                ) : null}
              </span>
            </span>
          </label>
        );
      })}
    </div>
  );
}

const CLIPS = [
  { still: "/media/app/theme-clip-1.jpg", title: "ws.theme.sample.clipOne", passages: [[12, 5], [34, 3], [71, 7]] },
  { still: "/media/app/theme-clip-2.jpg", title: "ws.theme.sample.clipTwo", passages: [[22, 9], [58, 4]] },
] as const;

/**
 * The campaign page at a small size, in the real tokens of a theme. Sizes are
 * in em, tied to the width of the card: 46em across, 26em on a phone, where the
 * menu is a sliver: it is what tells two light themes apart.
 */
function Preview({ theme }: { theme: AppTheme }) {
  const { t } = useI18n();
  return (
    <span aria-hidden="true" data-theme-preview={theme} className="@container block bg-background text-foreground">
      <span className="flex aspect-[16/10] text-[length:calc(100cqw/46)] leading-[1.35] max-md:aspect-[4/5] max-md:text-[length:calc(100cqw/26)]">
        <span className="flex w-[13em] shrink-0 flex-col gap-[0.4em] border-r border-border bg-rail p-[1em] max-md:w-[4.4em] max-md:p-[0.7em]">
          <span className="mb-[0.6em] flex items-center gap-[0.4em] font-semibold">
            <ProductMark className="origin-left scale-50" />
            <span className="-ml-[1.6em] max-md:hidden">ClipFactory</span>
          </span>
          <span className="h-[2.1em] truncate rounded-[0.4em] bg-muted px-[0.6em] py-[0.4em] font-medium">
            <span className="max-md:hidden">{t("ws.theme.sample.campaign")}</span>
          </span>
          <span className="truncate px-[0.6em] py-[0.4em] text-muted-foreground max-md:hidden">{t("ws.theme.sample.other")}</span>
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="flex h-[3.2em] shrink-0 items-center border-b border-border bg-surface px-[1.6em] text-muted-foreground max-md:px-[1.2em]">
            {t("ws.home.title")}
          </span>
          <span className="flex flex-1 flex-col gap-[1.4em] overflow-hidden p-[1.6em] max-md:gap-[1em] max-md:p-[1.2em]">
            <span className="flex items-center justify-between gap-[1em]">
              <span className="truncate text-[1.6em] font-semibold tracking-[-0.02em] max-md:text-[1.4em]">
                {t("ws.theme.sample.campaign")}
              </span>
              <span className="flex shrink-0 items-center gap-[0.4em] rounded-[0.5em] bg-action px-[0.8em] py-[0.5em] font-medium text-action-foreground">
                <PlusIcon className="size-[1.1em]" />
                <span className="max-md:hidden">{t("ws.theme.sample.add")}</span>
              </span>
            </span>
            <span className="block overflow-hidden rounded-[0.6em] border border-border bg-surface">
              {CLIPS.map((clip) => (
                <span key={clip.still} className="flex items-center gap-[1em] border-b border-border p-[0.9em] last:border-0">
                  {/* eslint-disable-next-line @next/next/no-img-element -- 10 KB, already at its size */}
                  <img src={clip.still} alt="" width={180} height={320} className="h-[7.2em] w-auto shrink-0 rounded-[0.3em]" />
                  <span className="min-w-0 flex-1">
                    <span className="line-clamp-2 font-medium">{t(clip.title)}</span>
                    <span className="relative mt-[0.8em] block h-[0.7em] bg-track">
                      {clip.passages.map(([left, width]) => (
                        <span key={left} className="absolute inset-y-0 bg-primary" style={{ left: `${left}%`, width: `${width}%` }} />
                      ))}
                    </span>
                  </span>
                  <span className="flex shrink-0 items-center gap-[0.3em] rounded-[0.3em] bg-ok-soft px-[0.6em] py-[0.3em] font-medium text-ok max-md:hidden">
                    <CircleCheckIcon className="size-[1em]" />
                    {t("ws.theme.sample.state")}
                  </span>
                </span>
              ))}
            </span>
          </span>
        </span>
      </span>
    </span>
  );
}
