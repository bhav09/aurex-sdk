"use client"

import * as React from "react"
import * as MenuPrimitives from "@radix-ui/react-dropdown-menu"
import { cn } from "@/lib/utils"

export const DropdownMenu = MenuPrimitives.Root
export const DropdownMenuTrigger = MenuPrimitives.Trigger
export const DropdownMenuGroup = MenuPrimitives.Group
export const DropdownMenuPortal = MenuPrimitives.Portal

export function DropdownMenuContent({
  className,
  sideOffset = 6,
  ...props
}: React.ComponentProps<typeof MenuPrimitives.Content>) {
  return (
    <MenuPrimitives.Portal>
      <MenuPrimitives.Content
        sideOffset={sideOffset}
        className={cn(
          "z-50 min-w-[10rem] overflow-hidden rounded-lg border border-white/10 bg-surface-raised p-1 text-foreground shadow-xl",
          className,
        )}
        {...props}
      />
    </MenuPrimitives.Portal>
  )
}

export function DropdownMenuItem({
  className,
  variant = "default",
  ...props
}: React.ComponentProps<typeof MenuPrimitives.Item> & {
  variant?: "default" | "destructive"
}) {
  return (
    <MenuPrimitives.Item
      data-variant={variant}
      className={cn(
        "relative flex cursor-pointer select-none items-center gap-2 rounded-md px-2.5 py-1.5 text-sm outline-none transition-colors hover:bg-white/10 focus:bg-white/10 data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        variant === "destructive" && "text-destructive hover:bg-destructive/15 focus:bg-destructive/15",
        className,
      )}
      {...props}
    />
  )
}

export function DropdownMenuLabel({
  className,
  ...props
}: React.ComponentProps<typeof MenuPrimitives.Label>) {
  return (
    <MenuPrimitives.Label
      className={cn("px-2.5 py-1.5 text-xs font-semibold text-white/60", className)}
      {...props}
    />
  )
}

export function DropdownMenuSeparator({
  className,
  ...props
}: React.ComponentProps<typeof MenuPrimitives.Separator>) {
  return (
    <MenuPrimitives.Separator
      className={cn("-mx-1 my-1 h-px bg-white/10", className)}
      {...props}
    />
  )
}
