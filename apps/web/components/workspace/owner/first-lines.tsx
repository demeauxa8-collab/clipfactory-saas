import type { ReactNode } from "react";
import { Disclosure } from "@/components/workspace/parts";

/** A list that lets the page be read: its first lines, the others one press away. */
export function FirstLines({ lines, first = 8, more }: { lines: ReactNode[]; first?: number; more: (count: number) => string }) {
  // One line behind a press takes the room of the press.
  const cut = lines.length > first + 1 ? first : lines.length;
  return (
    <>
      <ul className="divide-y divide-border border-y border-border">{lines.slice(0, cut)}</ul>
      {cut < lines.length ? (
        <div className="mt-2">
          <Disclosure label={more(lines.length - cut)}>
            <ul className="mt-2 divide-y divide-border border-y border-border">{lines.slice(cut)}</ul>
          </Disclosure>
        </div>
      ) : null}
    </>
  );
}
