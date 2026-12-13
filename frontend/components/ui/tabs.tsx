"use client"

import * as React from "react"
import * as TabsPrimitives from "@radix-ui/react-tabs"
import { cn } from "@/lib/utils"

export const Tabs = TabsPrimitives.Root

export function TabsList({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitives.List>) {
  return (
    <TabsPrimitives.List
      className={cn(
        "inline-flex h-9 items-center justify-center rounded-lg bg-surface-sunken p-1 text-white/60",
        className,
      )}
      {...props}
    />
  )
}

export function TabsTrigger({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitives.Trigger>) {
  return (
    <TabsPrimitives.Trigger
      className={cn(
        "inline-flex items-center justify-center whitespace-nowrap rounded-md px-3 py-1 text-sm font-medium transition-all disabled:pointer-events-none disabled:opacity-50 data-[state=active]:bg-surface-raised data-[state=active]:text-white data-[state=active]:shadow",
        className,
      )}
      {...props}
    />
  )
}

export function TabsContent({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitives.Content>) {
  return (
    <TabsPrimitives.Content
      className={cn("mt-2 focus-visible:outline-none", className)}
      {...props}
    />
  )
}
