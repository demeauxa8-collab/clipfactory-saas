import { ExternalLinkIcon } from "lucide-react";

/** Where a video comes from; only its name when the address cannot be opened. */
export function SourceLink({ url, label }: { url: string | null; label: string }) {
  if (!url) return <span className="block truncate text-[12px] text-muted-foreground">{label}</span>;
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="inline-flex max-w-full items-center gap-1 rounded-sm text-[12px] text-muted-foreground outline-none hover:text-foreground hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring max-md:relative max-md:py-1.5 max-md:after:absolute max-md:after:inset-x-0 max-md:after:-inset-y-2"
    >
      <span className="truncate">{label}</span>
      <ExternalLinkIcon aria-hidden="true" className="size-3 shrink-0" />
    </a>
  );
}
