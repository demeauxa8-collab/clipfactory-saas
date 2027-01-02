"use client";

import * as React from "react";
import { CheckIcon, PencilIcon } from "lucide-react";
import { Problem } from "@/components/workspace/problem";
import { Button } from "@/components/workspace/ui/button";
import type { DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** How long the pencil shows that the correction is saved. */
const SAVED_MS = 2500;

/** Leaves the form, once saved or given up. */
export type CloseEdit = (saved: boolean) => void;

/**
 * A text that turns into its form where it stands. The form is mounted each time it opens,
 * so it always starts from what is shown.
 * After @uiarc/inline-edit and @bollard/inline-edit, for several fields saved together.
 */
export function EditInPlace({
  label,
  heading,
  children,
  form,
}: {
  /** What the pencil corrects, for a screen reader. */
  label: string;
  /** Beside the pencil: a title, a name. */
  heading: React.ReactNode;
  children: React.ReactNode;
  form: (close: CloseEdit) => React.ReactNode;
}) {
  const { t } = useI18n();
  const [editing, setEditing] = React.useState(false);
  const [saved, setSaved] = React.useState(false);
  const pencil = React.useRef<HTMLButtonElement>(null);

  React.useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), SAVED_MS);
    return () => clearTimeout(timer);
  }, [saved]);

  if (editing)
    return (
      <div className="space-y-3">
        {heading}
        {form((done) => {
          setEditing(false);
          setSaved(done);
          requestAnimationFrame(() => pencil.current?.focus());
        })}
      </div>
    );
  return (
    <div>
      <div className="flex min-h-8 items-start gap-2 max-md:min-h-11">
        <div className="min-w-0 flex-1 pt-1 max-md:pt-2.5">{heading}</div>
        <span role="status" className="sr-only">
          {saved ? t("ws.edit.saved") : null}
        </span>
        <Button
          ref={pencil}
          type="button"
          variant="ghost"
          size="icon"
          aria-label={label}
          title={label}
          onClick={() => setEditing(true)}
          className="text-muted-foreground hover:text-foreground"
        >
          {saved ? <CheckIcon aria-hidden="true" className="text-foreground" /> : <PencilIcon aria-hidden="true" />}
        </Button>
      </div>
      {children}
    </div>
  );
}

/** Fields saved together. Escape gives them up; a failed save keeps what was typed and says why. */
export function EditForm({
  children,
  check,
  onSave,
  onClose,
  remove,
}: {
  children: React.ReactNode;
  /** What is wrong with the first field, before anything is sent. */
  check?: () => string | null;
  /** Null once saved, else the reason. */
  onSave: () => Promise<DescribedError | null>;
  onClose: CloseEdit;
  remove?: { label: string; run: () => Promise<DescribedError | null>; className?: string };
}) {
  const { t } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [wrong, setWrong] = React.useState<string | null>(null);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const form = React.useRef<HTMLFormElement>(null);
  const focusFirst = () =>
    (
      form.current?.querySelector<HTMLElement>("input:not([type=radio]), textarea") ??
      form.current?.querySelector("button")
    )?.focus();

  React.useEffect(focusFirst, []);

  async function run(action: () => Promise<DescribedError | null>) {
    if (busy) return;
    setBusy(true);
    const reason = await action();
    setBusy(false);
    if (reason) setError(reason);
    else onClose(true);
  }

  return (
    <form
      ref={form}
      noValidate
      className="space-y-4"
      onChange={() => setWrong(null)}
      onSubmit={(event) => {
        event.preventDefault();
        const reason = check?.() ?? null;
        setWrong(reason);
        setError(null);
        if (reason) focusFirst();
        else void run(onSave);
      }}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        onClose(false);
      }}
    >
      {/* Said above the field it is about, which takes the focus: beside the button, a phone has scrolled past it. */}
      {wrong ? (
        <p role="alert" className="text-[13px] text-destructive">
          {wrong}
        </p>
      ) : null}
      {children}
      {error ? <Problem error={error} /> : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" inactive={busy}>
          {t(busy ? "ws.edit.saving" : "ws.edit.save")}
        </Button>
        <Button type="button" variant="ghost" onClick={() => onClose(false)}>
          {t("ws.edit.cancel")}
        </Button>
        {remove ? (
          <Button
            type="button"
            variant="ghost"
            inactive={busy}
            onClick={() => void run(remove.run)}
            className={cn("text-destructive", remove.className)}
          >
            {remove.label}
          </Button>
        ) : null}
      </div>
    </form>
  );
}
