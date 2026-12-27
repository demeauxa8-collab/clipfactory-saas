"use client"

// shadcn dialog (radix-nova). `variant="drawer"` is its sheet, from the left edge.
import * as React from "react"
import * as DialogPrimitive from "@radix-ui/react-dialog"
import { XIcon } from "lucide-react"

import { Button } from "@/components/workspace/ui/button"
import { cn } from "@/lib/utils"

const Dialog = DialogPrimitive.Root
const DialogTrigger = DialogPrimitive.Trigger
const DialogClose = DialogPrimitive.Close

const VARIANTS = {
  center:
    "ws-dialog inset-x-4 top-1/2 mx-auto max-h-[calc(100dvh-2rem)] max-w-[560px] -translate-y-1/2 overflow-y-auto rounded-xl p-6 shadow-md ring-1 ring-foreground/10 max-sm:p-4",
  drawer: "ws-drawer inset-y-0 left-0 flex w-[280px] max-w-[85vw] flex-col border-r border-border",
} as const

function DialogContent({
  className,
  children,
  closeLabel,
  variant = "center",
  onOpenAutoFocus,
  onCloseAutoFocus,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & {
  closeLabel: string
  variant?: keyof typeof VARIANTS
}) {
  // Radix only gives the focus back to a DialogTrigger: a window opened from code would leave
  // the keyboard at the top of the page.
  const opener = React.useRef<Element | null>(null)
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="ws-overlay fixed inset-0 z-50 bg-scrim" />
      <DialogPrimitive.Content
        className={cn(
          "fixed z-50 bg-popover text-sm text-popover-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring",
          VARIANTS[variant],
          className
        )}
        onOpenAutoFocus={(event) => {
          opener.current = document.activeElement
          onOpenAutoFocus?.(event)
        }}
        onCloseAutoFocus={(event) => {
          onCloseAutoFocus?.(event)
          const from = opener.current
          if (event.defaultPrevented || !(from instanceof HTMLElement) || from === document.body) return
          event.preventDefault()
          from.focus()
        }}
        {...props}
      >
        {children}
        <DialogPrimitive.Close asChild>
          <Button variant="ghost" size="icon" className="absolute top-3 right-3">
            <XIcon aria-hidden="true" />
            <span className="sr-only">{closeLabel}</span>
          </Button>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  )
}

function DialogTitle({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Title>) {
  return (
    <DialogPrimitive.Title
      className={cn("pr-10 text-[17px] leading-snug font-semibold tracking-[-0.01em] text-balance", className)}
      {...props}
    />
  )
}

function DialogDescription({
  className,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Description>) {
  return (
    <DialogPrimitive.Description
      className={cn("text-[14px] leading-relaxed text-muted-foreground", className)}
      {...props}
    />
  )
}

export { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle, DialogTrigger }
