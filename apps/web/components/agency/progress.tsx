import { cn } from "@/lib/utils";

export type Step = "yes" | "no" | "current" | "todo";

/** Up to this many, one mark per clip; above, a plain bar. */
const MARKS = 24;

/**
 * How far, and what was decided, told by shape: a full mark is a yes, a thin one
 * a no, a tall one is the clip on screen. Reads the same in every theme.
 */
export function Progress({ steps, label, className }: { steps: Step[]; label: string; className?: string }) {
  const done = steps.filter((step) => step === "yes" || step === "no").length;
  return (
    <div
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={steps.length}
      aria-valuenow={done}
      aria-valuetext={label}
      aria-label={label}
      className={cn("flex h-3 items-center gap-1", className)}
    >
      {steps.length <= MARKS ? (
        steps.map((step, index) => (
          <span
            key={index}
            className={cn(
              "flex-1",
              step === "yes" && "h-1.5 bg-foreground",
              step === "no" && "h-0.5 bg-foreground",
              step === "current" && "h-3 bg-primary",
              step === "todo" && "h-1.5 bg-tick/45",
            )}
          />
        ))
      ) : (
        <span className="relative h-1.5 flex-1 overflow-hidden rounded-sm bg-tick/45">
          <span
            className="absolute inset-0 origin-left bg-foreground transition-transform duration-200 ease-out motion-reduce:transition-none"
            style={{ transform: `scaleX(${done / steps.length})` }}
          />
        </span>
      )}
    </div>
  );
}
