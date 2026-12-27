// shadcn input and textarea (radix-nova), restyled. 16px on a phone: iOS zooms below it.
import * as React from "react"

import { cn } from "@/lib/utils"

const field =
  "w-full min-w-0 scroll-mt-28 rounded-md border border-input bg-surface px-3 text-[14px] transition-colors duration-150 outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/30 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-2 aria-invalid:ring-destructive/20 max-md:text-[16px]"

function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn(field, "h-9 max-md:h-11", className)} {...props} />
}

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea className={cn(field, "field-sizing-content min-h-16 py-2 leading-relaxed", className)} {...props} />
  )
}

export { Input, Textarea }
