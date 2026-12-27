"use client";

import * as React from "react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { Problem } from "@/components/workspace/problem";
import { useRefresh } from "@/components/workspace/refresh";
import { Button } from "@/components/workspace/ui/button";
import { Input, Textarea } from "@/components/workspace/ui/input";
import { apiFetch } from "@/lib/api";
import { describeApiError, type DescribedError } from "@/lib/api-errors";
import { useI18n } from "@/lib/i18n/client";

const list = (value: string, separator: string) =>
  value
    .split(separator)
    .map((entry) => entry.trim())
    .filter(Boolean);

/** Limits are the API's (CampaignIn). Only the name is required. */
export function NewCampaignForm() {
  const { t } = useI18n();
  const router = useRouter();
  const refresh = useRefresh();
  const nameRef = React.useRef<HTMLInputElement>(null);
  const [nameError, setNameError] = React.useState(false);
  const [error, setError] = React.useState<DescribedError | null>(null);
  const [busy, setBusy] = React.useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const text = (field: string) => String(data.get(field) ?? "").trim();
    if (!text("name")) {
      setNameError(true);
      nameRef.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const campaign = await apiFetch<{ id: string }>("/campaigns", {
        method: "POST",
        json: {
          name: text("name"),
          audience: text("audience"),
          goal: text("goal"),
          niche: text("niche"),
          tone: text("tone"),
          avoid_topics: list(text("avoid"), ","),
          example_hooks: list(text("hooks"), "\n"),
        },
      });
      router.push(`/app/campaigns/${campaign.id}` as Route);
      // The menu lists campaigns: read it again with the new one.
      refresh();
    } catch (caught) {
      setError(describeApiError(caught, t));
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="mt-6 space-y-6 rounded-xl border border-border bg-surface p-6 max-md:p-4"
    >
      <Field id="name" label={t("ws.create.name.label")} error={nameError ? t("ws.create.name.error") : undefined}>
        <Input
          ref={nameRef}
          id="name"
          name="name"
          required
          maxLength={80}
          autoComplete="off"
          placeholder={t("ws.create.name.placeholder")}
          aria-invalid={nameError || undefined}
          aria-describedby={nameError ? "name-error" : undefined}
          onChange={() => setNameError(false)}
        />
      </Field>
      <Field id="audience" optional label={t("ws.create.audience.label")} help={t("ws.create.audience.help")}>
        <Textarea
          id="audience"
          name="audience"
          maxLength={400}
          aria-describedby="audience-help"
          placeholder={t("ws.create.audience.placeholder")}
        />
      </Field>
      <Field id="goal" optional label={t("ws.create.goal.label")} help={t("ws.create.goal.help")}>
        <Textarea
          id="goal"
          name="goal"
          maxLength={400}
          aria-describedby="goal-help"
          placeholder={t("ws.create.goal.placeholder")}
        />
      </Field>
      <div className="grid grid-cols-2 gap-6 max-md:grid-cols-1">
        <Field id="niche" optional label={t("ws.create.niche.label")}>
          <Input id="niche" name="niche" maxLength={120} placeholder={t("ws.create.niche.placeholder")} />
        </Field>
        <Field id="tone" optional label={t("ws.create.tone.label")}>
          <Input id="tone" name="tone" maxLength={120} placeholder={t("ws.create.tone.placeholder")} />
        </Field>
      </div>
      <Field id="avoid" optional label={t("ws.create.avoid.label")} help={t("ws.create.avoid.help")}>
        <Input
          id="avoid"
          name="avoid"
          maxLength={400}
          aria-describedby="avoid-help"
          placeholder={t("ws.create.avoid.placeholder")}
        />
      </Field>
      <Field id="hooks" optional label={t("ws.create.hooks.label")} help={t("ws.create.hooks.help")}>
        <Textarea
          id="hooks"
          name="hooks"
          maxLength={2000}
          aria-describedby="hooks-help"
          placeholder={t("ws.create.hooks.placeholder")}
        />
      </Field>
      <div className="border-t border-border pt-5">
        {error ? <Problem error={error} className="mb-3 text-[14px]" /> : null}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Button type="submit" size="lg" disabled={busy} className="max-md:w-full">
            {t(busy ? "ws.create.busy" : "ws.create.submit")}
          </Button>
          <p className="text-[13px] text-muted-foreground">{t("ws.create.next")}</p>
        </div>
      </div>
    </form>
  );
}

function Field({
  id,
  label,
  help,
  error,
  optional = false,
  children,
}: {
  id: string;
  label: string;
  help?: string;
  error?: string;
  optional?: boolean;
  children: React.ReactNode;
}) {
  const { t } = useI18n();
  return (
    <div>
      <label htmlFor={id} className="block text-[14px] font-medium">
        {label}
        {optional ? <span className="font-normal text-muted-foreground"> ({t("ws.create.optional")})</span> : null}
      </label>
      {help ? (
        <p id={`${id}-help`} className="mt-0.5 text-[13px] text-muted-foreground">
          {help}
        </p>
      ) : null}
      <div className="mt-1.5">{children}</div>
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-1.5 text-[13px] text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
