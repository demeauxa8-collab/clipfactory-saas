import * as React from "react";
import { Undo2Icon, type LucideIcon } from "lucide-react";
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
  titleRef,
  titleLabel,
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
  /** Lets the page put the reading there when the button just pressed is gone. */
  titleRef?: React.Ref<HTMLHeadingElement>;
  /** Says what the title is, to someone who has never seen this page. */
  titleLabel?: string;
  meta?: React.ReactNode;
  /** A form is open: on a phone it needs the room of the title. */
  asking?: boolean;
  children: React.ReactNode;
}) {
  return (
    <main
      id="main-content"
      className="mx-auto flex min-h-0 w-full max-w-[1040px] flex-1 items-center justify-center gap-14 px-8 py-6 max-lg:gap-8 max-md:flex-col max-md:gap-3 max-md:px-4 max-md:pt-3 max-md:pb-[max(1rem,env(safe-area-inset-bottom))]"
    >
      <h1 className="sr-only">{heading}</h1>
      <DeskProgress {...progress} className="w-full md:hidden" />
      <div className="ag-stage">
        <div>{stage}</div>
      </div>
      <div className="w-[380px] shrink-0 max-lg:w-[320px] max-md:w-full">
        <div aria-live="polite" className={asking ? "max-md:hidden" : "md:flex md:h-36 md:flex-col md:justify-end"}>
          {titleLabel ? <p className="mb-1 text-[13px] text-muted-foreground max-md:hidden">{titleLabel}</p> : null}
          <h2
            ref={titleRef}
            tabIndex={titleRef ? -1 : undefined}
            className="line-clamp-4 text-[20px] leading-snug font-semibold tracking-[-0.015em] max-md:line-clamp-2 max-md:h-11 max-md:text-[16px] max-md:tracking-normal rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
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

export type ProgressState = {
  steps: Step[];
  spoken: string;
  position: string;
  /** What the count adds up to so far: "24 gardés". */
  tally?: string;
  /** Clips per long video, in order. */
  groups?: number[];
};

/** Where one is in the batch. A single clip needs no counter; without steps, only the words are left. */
export function DeskProgress({
  steps,
  spoken,
  position,
  tally,
  groups,
  className,
}: ProgressState & { className?: string }) {
  if (!steps.length && position)
    return <p className={cn("text-center text-[14px] font-medium", className)}>{position}</p>;
  if (steps.length < 2) return null;
  return (
    <div className={cn("flex items-center gap-4", className)}>
      <Progress steps={steps} label={spoken} groups={groups} className="flex-1" />
      <p className="text-[14px] font-medium whitespace-nowrap tabular-nums">
        {position}
        {tally ? <span className="ml-3 font-normal text-muted-foreground">{tally}</span> : null}
      </p>
    </div>
  );
}

type Way = {
  /** The answer given before, when the clip is opened again. */
  pressed?: boolean;
  label: string;
  icon: LucideIcon;
  onPress: (event: React.MouseEvent<HTMLButtonElement>) => void;
};

/**
 * No, change, yes: a real question, so three equal answers and none put forward. A
 * filled one is the answer already given.
 */
export function ThreeWays({ ways }: { ways: [Way, Way, Way] }) {
  return (
    <div className="mt-5 grid grid-cols-3 gap-2 max-md:mt-3">
      {ways.map(({ label, icon: Icon, onPress, pressed }) => (
        <Button
          key={label}
          variant={pressed ? "default" : "outline"}
          aria-pressed={pressed}
          className="h-16 flex-col gap-1 px-2 text-[15px] max-md:h-16 max-md:px-2"
          onClick={onPress}
        >
          <Icon aria-hidden="true" className="size-5!" />
          {label}
        </Button>
      ))}
    </div>
  );
}

/**
 * Yes on the right and filled, no on the left and outlined: the same place, the same
 * weight, every time. With `keys`, each button shows the letter that presses it.
 */
export function TwoWays({ no, yes, keys }: { no: Way; yes: Way; keys?: [no: string, yes: string] }) {
  return (
    <div className="mt-5 grid grid-cols-2 gap-3 max-md:mt-3">
      {[no, yes].map(({ label, icon: Icon, onPress }, index) => {
        return (
          <Button
            key={label}
            variant={index ? "default" : "outline"}
            className="relative h-14 text-[16px] max-md:h-14"
            onClick={onPress}
            aria-keyshortcuts={keys?.[index]}
          >
            <Icon aria-hidden="true" className="size-5!" />
            {label}
            {keys ? <Key className={cn("absolute", index ? "right-3" : "left-3")}>{keys[index]}</Key> : null}
          </Button>
        );
      })}
    </div>
  );
}

/** The key that does the same thing, shown where there is a keyboard. */
export function Key({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <kbd
      aria-hidden="true"
      className={cn(
        "flex size-5 items-center justify-center rounded-sm border border-current/35 font-sans text-[11px] font-medium max-lg:hidden pointer-coarse:hidden",
        className,
      )}
    >
      {children}
    </kbd>
  );
}

/** Under the buttons: what was just answered, by shape and by word, and the way back to it. */
export function StepBack({
  label,
  said,
  icon: Icon,
  title,
  onPress,
  shortcut,
}: {
  label: string;
  said: string;
  icon: LucideIcon;
  /** The clip it was about, on hover. */
  title: string;
  onPress: () => void;
  shortcut?: string;
}) {
  return (
    <>
      <span className="flex items-center gap-1.5 text-foreground" title={title}>
        <Icon aria-hidden="true" className="size-4 shrink-0" />
        {said}
      </span>
      <span aria-hidden="true">·</span>
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2 text-foreground"
        onClick={onPress}
        aria-keyshortcuts={shortcut}
      >
        <Undo2Icon aria-hidden="true" />
        {label}
        {shortcut ? <Key className="ml-1">{shortcut}</Key> : null}
      </Button>
    </>
  );
}

/** The line that keeps its height whatever it says, so the buttons above never move. */
export function UnderWays({ children }: { children?: React.ReactNode }) {
  return <div className="mt-3 flex h-11 items-center gap-2 text-[13px] text-muted-foreground md:h-8">{children}</div>;
}
