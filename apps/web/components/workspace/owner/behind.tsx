"use client";

import Link, { useLinkStatus } from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";
import { ChevronDownIcon, LoaderCircleIcon } from "lucide-react";
import { cn } from "@/lib/utils";

/** A number that opens on the people behind it, where it stands. Pressed again, it closes. */
export function Behind({ name, open, className, children }: { name: string; open: boolean; className: string; children: ReactNode }) {
  return (
    <Link
      href={(open ? "/app/admin" : `/app/admin?stop=${name}`) as Route}
      scroll={false}
      prefetch={false}
      role="button"
      aria-expanded={open}
      className={className}
    >
      {children}
      <Mark open={open} />
    </Link>
  );
}

/** The list comes from the server: what was pressed says that it was heard. */
function Mark({ open }: { open: boolean }) {
  const { pending } = useLinkStatus();
  const Icon = pending ? LoaderCircleIcon : ChevronDownIcon;
  return (
    <Icon
      aria-hidden="true"
      className={cn(
        "size-3.5 shrink-0 motion-reduce:transition-none",
        pending ? "animate-spin motion-reduce:animate-none" : "transition-transform duration-150 ease-out",
        open && !pending && "rotate-180",
      )}
    />
  );
}
