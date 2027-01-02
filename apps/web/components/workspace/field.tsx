"use client";

import * as React from "react";
import { useI18n } from "@/lib/i18n/client";

/** A question of a form: its name, what helps to answer, the field, what is wrong with it. */
export function Field({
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
