"use client"

import * as React from "react"
import * as AvatarPrimitives from "@radix-ui/react-avatar"
import { cn } from "@/lib/utils"

export function Avatar({
  className,
  ...props
}: React.ComponentProps<typeof AvatarPrimitives.Root>) {
  return (
    <AvatarPrimitives.Root
      className={cn(
        "relative flex h-9 w-9 shrink-0 overflow-hidden rounded-full border border-white/10",
        className,
      )}
      {...props}
    />
  )
}

export function AvatarImage({
  className,
  ...props
}: React.ComponentProps<typeof AvatarPrimitives.Image>) {
  return (
    <AvatarPrimitives.Image
      className={cn("aspect-square h-full w-full object-cover", className)}
      {...props}
    />
  )
}

export function AvatarFallback({
  className,
  ...props
}: React.ComponentProps<typeof AvatarPrimitives.Fallback>) {
  return (
    <AvatarPrimitives.Fallback
      className={cn(
        "flex h-full w-full items-center justify-center rounded-full bg-surface-raised text-xs font-semibold text-white/80",
        className,
      )}
      {...props}
    />
  )
}
