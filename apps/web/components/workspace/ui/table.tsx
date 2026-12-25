// shadcn table (radix-nova): same elements, app density.
import * as React from "react"

import { cn } from "@/lib/utils"

function Table({ className, ...props }: React.ComponentProps<"table">) {
  return (
    <div className="overflow-hidden rounded-md border border-border bg-surface">
      <table className={cn("w-full table-fixed text-[13px]", className)} {...props} />
    </div>
  )
}

function TableHeader(props: React.ComponentProps<"thead">) {
  return <thead {...props} />
}

function TableBody(props: React.ComponentProps<"tbody">) {
  return <tbody {...props} />
}

function TableRow({ className, ...props }: React.ComponentProps<"tr">) {
  return (
    <tr
      className={cn(
        "border-b border-border transition-colors duration-150 last:border-0 [tbody>&]:hover:bg-background",
        className
      )}
      {...props}
    />
  )
}

function TableHead({ className, ...props }: React.ComponentProps<"th">) {
  return (
    <th
      scope="col"
      className={cn(
        "h-9 bg-background px-3 text-left align-middle text-[12px] font-medium text-muted-foreground first:pl-4 last:pr-4",
        className
      )}
      {...props}
    />
  )
}

function TableCell({ className, ...props }: React.ComponentProps<"td">) {
  return (
    <td
      className={cn("h-14 px-3 py-2 align-middle first:pl-4 last:pr-4", className)}
      {...props}
    />
  )
}

export { Table, TableBody, TableCell, TableHead, TableHeader, TableRow }
