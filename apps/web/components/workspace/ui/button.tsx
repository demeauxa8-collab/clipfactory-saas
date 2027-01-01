// shadcn button (radix-nova), restyled to the app tokens: 32px on a pointer, 44px on a phone.
import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-full border border-transparent text-[14px] font-medium whitespace-nowrap transition-[background-color,border-color,color,transform] duration-150 outline-none select-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-action text-action-foreground hover:bg-action-hover",
        outline: "border-border bg-surface hover:bg-muted",
        ghost: "hover:bg-muted",
        link: "px-0! text-primary underline underline-offset-4 hover:no-underline",
      },
      size: {
        default: "h-8 px-4 max-md:h-11 max-md:px-5",
        sm: "h-7 px-3 text-[13px] max-md:h-11 max-md:px-4",
        lg: "h-10 px-5 max-md:h-11",
        icon: "size-8 max-md:size-11",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  }
)

function Button({
  className,
  variant,
  size,
  asChild = false,
  inactive = false,
  onClick,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
    /** Cannot act for now. Unlike `disabled` it keeps the focus: a keyboard never restarts from the top of the page. */
    inactive?: boolean
  }) {
  const Comp = asChild ? Slot : "button"
  return (
    <Comp
      className={cn(buttonVariants({ variant, size }), inactive && "pointer-events-none opacity-50", className)}
      aria-disabled={inactive || undefined}
      // Enter in a field of its form clicks it too: nothing is sent twice.
      onClick={inactive ? (event) => event.preventDefault() : onClick}
      {...props}
    />
  )
}

export { Button }
