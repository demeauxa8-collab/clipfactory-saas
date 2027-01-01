"use client";

import * as React from "react";
import { LoaderCircleIcon } from "lucide-react";
import type { ActOnProspect } from "@/components/workspace/prospects/use-prospect";
import { Button } from "@/components/workspace/ui/button";

/** A button that waits by itself, until the page says what it did. */
export function ActButton({
  act,
  name,
  icon,
  children,
  ...props
}: {
  act: ActOnProspect;
  /** What it does, as `act.run` is told. */
  name: string;
  icon?: React.ReactNode;
} & React.ComponentProps<typeof Button>) {
  const waits = act.doing === name;
  return (
    <Button type="button" aria-busy={waits || undefined} disabled={waits} {...props}>
      {waits ? <LoaderCircleIcon aria-hidden="true" className="animate-spin motion-reduce:animate-none" /> : icon}
      {children}
    </Button>
  );
}
