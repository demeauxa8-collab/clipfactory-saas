import Link from "next/link";
import type { Route } from "next";
import { cn } from "@/lib/utils";

export function ProductMark({ className }: { className?: string }) {
  return (
    <span className={cn("cf-mark", className)} aria-hidden="true">
      <span />
      <span />
      <span />
    </span>
  );
}

export function ProductBrand({
  href = "/",
  compact = false,
  label = "ClipFactory home",
}: {
  href?: Route;
  compact?: boolean;
  label?: string;
}) {
  return (
    <Link className="cf-brand" href={href} aria-label={label}>
      <ProductMark />
      {!compact ? <span>ClipFactory</span> : null}
    </Link>
  );
}
