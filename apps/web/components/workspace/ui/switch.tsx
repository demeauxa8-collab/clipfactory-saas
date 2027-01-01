import type * as React from "react";
import { cn } from "@/lib/utils";

/**
 * On or off, and it counts at once. After @uiarc/switch: the thumb stretches under the finger, then
 * travels. A plain button, so that a tap made before React has the page is kept like the others.
 */
export function Switch({
  checked,
  onChange,
  className,
  ...props
}: { checked: boolean; onChange: (checked: boolean) => void } & Omit<
  React.ComponentProps<"button">,
  "type" | "role" | "onChange" | "onClick" | "children"
>) {
  return (
    <button
      {...props}
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={cn(
        "group/switch relative flex h-6 w-10.5 shrink-0 cursor-pointer items-center rounded-full bg-input p-0.75 outline-none transition-colors duration-150 after:absolute after:-inset-2.5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background aria-checked:bg-primary",
        className,
      )}
    >
      <span
        aria-hidden="true"
        // uikit-disable layout-property-animation: alone in a box of fixed size, nothing around it moves
        className="h-4.5 w-4.5 rounded-full bg-surface transition-[translate,width] duration-150 ease-out group-aria-checked/switch:translate-x-4.5 group-aria-checked/switch:bg-primary-foreground group-active/switch:w-6 group-active/switch:group-aria-checked/switch:translate-x-3 motion-reduce:transition-none"
      />
    </button>
  );
}
