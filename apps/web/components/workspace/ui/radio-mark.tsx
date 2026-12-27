import { CheckIcon } from "lucide-react";
import { cn } from "@/lib/utils";

/** Beside the name of a picture that can be chosen: the ring around it is not only a colour. */
export function RadioMark({ checked, className }: { checked: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-4 shrink-0 items-center justify-center rounded-full border",
        checked ? "border-primary bg-primary text-primary-foreground" : "border-input",
        className,
      )}
    >
      {checked ? <CheckIcon className="size-3" strokeWidth={3} /> : null}
    </span>
  );
}
