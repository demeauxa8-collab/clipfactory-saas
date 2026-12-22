import * as React from "react";
import type { LucideIcon } from "lucide-react";
import { Button } from "@/components/workspace/ui/button";
import { cn } from "@/lib/utils";
import { Progress, type Step } from "./progress";

/**
 * One clip and one question, for the agency that sorts and for the client who
 * answers: the picture on the left, the decision beside it; on a phone, the
 * decision under the thumb. The two buttons never move from clip to clip.
 */
export function ClipDesk({
  heading,
  steps,
  spoken,
  position,
  back,
  stage,
  title,
  meta,
  asking = false,
  children,
}: {
  /** The page's own name, for a screen reader. */
  heading: string;
  steps: Step[];
  spoken: string;
  position: string;
  /** Null keeps its room, so the first clip sits where the others will. */
  back?: React.ReactNode | null;
  stage: React.ReactNode;
  title: string;
  meta?: React.ReactNode;
  /** A form is open: on a phone it needs the room of the title. */
  asking?: boolean;
  children: React.ReactNode;
}) {
  // A single clip needs no counter.
  const progress = steps.length > 1 && (
    <>
      {back}
      <Progress steps={steps} label={spoken} className="flex-1" />
      <p className="text-[14px] font-medium tabular-nums">{position}</p>
    </>
  );
  return (
    <main className="mx-auto flex min-h-0 w-full max-w-[1040px] flex-1 items-center justify-center gap-14 px-8 py-6 max-lg:gap-8 max-md:flex-col max-md:gap-3 max-md:px-4 max-md:pt-3 max-md:pb-[max(1rem,env(safe-area-inset-bottom))]">
      <h1 className="sr-only">{heading}</h1>
      <div className={cn("flex w-full items-center gap-4 md:hidden", back !== undefined && "min-h-11")}>{progress}</div>
      <div className="ag-stage">
        <div>{stage}</div>
      </div>
      <div className="w-[380px] shrink-0 max-lg:w-[320px] max-md:w-full">
        <div className="mb-4 flex min-h-8 items-center gap-4 max-md:hidden">{progress}</div>
        <div aria-live="polite" className={asking ? "max-md:hidden" : "md:flex md:h-34 md:flex-col md:justify-end"}>
          <h2 className="line-clamp-3 text-[20px] leading-snug font-semibold tracking-[-0.015em] max-md:line-clamp-2 max-md:h-11 max-md:text-[16px] max-md:tracking-normal">
            {title}
          </h2>
          {meta ? (
            <p className="mt-1.5 line-clamp-2 text-[14px] leading-normal text-muted-foreground max-md:hidden">{meta}</p>
          ) : null}
        </div>
        {children}
      </div>
    </main>
  );
}

type Way = {
  label: string;
  icon: LucideIcon;
  onPress: (event: React.MouseEvent<HTMLButtonElement>) => void;
  keys?: string;
};

/** Yes on the right and filled, no on the left and outlined: the same place, the same weight, every time. */
export function TwoWays({ no, yes }: { no: Way; yes: Way }) {
  return (
    <div className="mt-5 grid grid-cols-2 gap-3 max-md:mt-3">
      {[no, yes].map(({ label, icon: Icon, onPress, keys }, index) => (
        <Button
          key={label}
          variant={index ? "default" : "outline"}
          className="h-14 text-[16px] max-md:h-14"
          onClick={onPress}
          aria-keyshortcuts={keys}
        >
          <Icon aria-hidden="true" className="size-5!" />
          {label}
        </Button>
      ))}
    </div>
  );
}
