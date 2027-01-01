import type { ReactNode } from "react";

/** The next gesture, at hand at the bottom of the panel however long it is. */
export function Bar({ children }: { children: ReactNode }) {
  return (
    <div className="sticky bottom-0 z-20 -mx-4 mt-auto -mb-8 border-t border-border bg-surface px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] @min-[960px]:-mx-6 @min-[960px]:px-6">
      {children}
    </div>
  );
}
