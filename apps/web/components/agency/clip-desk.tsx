import * as React from "react";
import { ArrowLeftIcon, ArrowRightIcon, Undo2Icon, type LucideIcon } from "lucide-react";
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
  progress,
  stage,
  title,
  meta,
  asking = false,
  children,
}: {
  /** The page's own name, for a screen reader. */
  heading: string;
  /** Shown here on a phone; the page's own bar shows it on a wider screen. */
  progress: ProgressState;
  stage: React.ReactNode;
  title: string;
  meta?: React.ReactNode;
  /** A form is open: on a phone it needs the room of the title. */
  asking?: boolean;
  children: React.ReactNode;
}) {
  return (
    <main className="mx-auto flex min-h-0 w-full max-w-[1040px] flex-1 items-center justify-center gap-14 px-8 py-6 max-lg:gap-8 max-md:flex-col max-md:gap-3 max-md:px-4 max-md:pt-3 max-md:pb-[max(1rem,env(safe-area-inset-bottom))]">
      <h1 className="sr-only">{heading}</h1>
      <DeskProgress {...progress} className="w-full md:hidden" />
      <div className="ag-stage">
        <div>{stage}</div>
      </div>
      <div className="w-[380px] shrink-0 max-lg:w-[320px] max-md:w-full">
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

type ProgressState = {
  steps: Step[];
  spoken: string;
  position: string;
};

/** Where one is in the batch. A single clip needs no counter. */
export function DeskProgress({ steps, spoken, position, className }: ProgressState & { className?: string }) {
  if (steps.length < 2) return null;
  return (
    <div className={cn("flex items-center gap-4", className)}>
      <Progress steps={steps} label={spoken} className="flex-1" />
      <p className="text-[14px] font-medium whitespace-nowrap tabular-nums">{position}</p>
    </div>
  );
}

type Way = {
  label: string;
  icon: LucideIcon;
  onPress: (event: React.MouseEvent<HTMLButtonElement>) => void;
};

/**
 * Yes on the right and filled, no on the left and outlined: the same place, the same
 * weight, every time. With `keys`, each button shows the arrow that presses it.
 */
export function TwoWays({ no, yes, keys = false }: { no: Way; yes: Way; keys?: boolean }) {
  return (
    <div className="mt-5 grid grid-cols-2 gap-3 max-md:mt-3">
      {[no, yes].map(({ label, icon: Icon, onPress }, index) => {
        const Arrow = index ? ArrowRightIcon : ArrowLeftIcon;
        return (
          <Button
            key={label}
            variant={index ? "default" : "outline"}
            className="relative h-14 text-[16px] max-md:h-14"
            onClick={onPress}
            aria-keyshortcuts={keys ? (index ? "ArrowRight" : "ArrowLeft") : undefined}
          >
            <Icon aria-hidden="true" className="size-5!" />
            {label}
            {keys ? (
              <kbd
                aria-hidden="true"
                className={cn(
                  "absolute flex size-5 items-center justify-center rounded-sm border border-current/35 max-lg:hidden pointer-coarse:hidden",
                  index ? "right-3" : "left-3",
                )}
              >
                <Arrow className="size-3!" />
              </kbd>
            ) : null}
          </Button>
        );
      })}
    </div>
  );
}

/** Under the two buttons: what was just answered, and the way back to it. */
export function StepBack({
  label,
  said,
  title,
  onPress,
  keys,
}: {
  label: string;
  said: string;
  title: string;
  onPress: () => void;
  keys?: string;
}) {
  return (
    <>
      <Button variant="ghost" size="sm" className="-ml-2.5 text-foreground" onClick={onPress} aria-keyshortcuts={keys}>
        <Undo2Icon aria-hidden="true" />
        {label}
      </Button>
      <span className="min-w-0 flex-1 truncate" title={title}>
        {said}
        {" : "}
        {title}
      </span>
    </>
  );
}

/** The line that keeps its height whatever it says, so the buttons above never move. */
export function UnderWays({ children }: { children?: React.ReactNode }) {
  return <div className="mt-3 flex h-11 items-center gap-2 text-[13px] text-muted-foreground md:h-8">{children}</div>;
}
