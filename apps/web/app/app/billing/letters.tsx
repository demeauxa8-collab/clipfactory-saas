"use client";

import * as React from "react";
import { Problem } from "@/components/workspace/problem";
import { Switch } from "@/components/workspace/ui/switch";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

/** The one e-mail the app sends by itself. The link at its foot leads here. */
export function Letters({ email, wanted }: { email: string; wanted: boolean }) {
  const { t } = useI18n();
  const [on, setOn] = React.useState(wanted);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const saved = React.useRef(wanted);
  const saving = React.useRef<Promise<void>>(Promise.resolve());
  const choices = React.useRef(0);
  const button = React.useRef<HTMLButtonElement>(null);

  // The page comes in two parts: the browser looked for this place before it was there.
  React.useEffect(() => {
    if (window.location.hash !== "#e-mails" || window.scrollY > 0) return;
    button.current?.focus({ preventScroll: true });
    button.current?.scrollIntoView({ block: "center" });
  }, []);

  function choose(next: boolean) {
    const choice = ++choices.current;
    setOn(next);
    setError(null);
    // One after the other: the last one chosen is the last one written.
    saving.current = saving.current.then(async () => {
      try {
        await apiFetch("/me/letters", { method: "PUT", json: { wanted: next }, keepalive: true });
        saved.current = next;
      } catch (caught) {
        // Chosen again meanwhile: only the last one is on screen.
        if (choice !== choices.current) return;
        setOn(saved.current);
        setError(describeApiError(caught, t));
      }
    });
  }

  return (
    // Apart from the subscription: on a phone, "cancel" would be right above the switch.
    <section id="e-mails" className="mt-12 scroll-mt-20 border-y border-border py-4 text-[14px]">
      <div className="flex items-center gap-8 max-md:gap-5">
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">
            <label htmlFor="letters-wanted">{t("billing.letters.title")}</label>
          </h2>
          <p
            id="letters-when"
            className="mt-0.5 leading-relaxed text-pretty text-muted-foreground [overflow-wrap:anywhere]"
          >
            {on ? t("billing.letters.body", { email }) : t("billing.letters.off")}
          </p>
        </div>
        <Switch ref={button} id="letters-wanted" aria-describedby="letters-when" checked={on} onChange={choose} />
      </div>
      {error ? <Problem error={error} className="mt-3" /> : null}
    </section>
  );
}
