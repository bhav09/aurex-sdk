"use client"

import * as React from "react"
import * as SelectPrimitives from "@radix-ui/react-select"
import { Check, ChevronDown } from "lucide-react"
import { cn } from "@/lib/utils"

export const Select = SelectPrimitives.Root
export const SelectGroup = SelectPrimitives.Group
export const SelectValue = SelectPrimitives.Value

export function SelectTrigger({
  className,
  children,
  ...props
}: React.ComponentProps<typeof SelectPrimitives.Trigger>) {
  return (
    <SelectPrimitives.Trigger
      className={cn(
        "flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    >
      {children}
      <SelectPrimitives.Icon asChild>
        <ChevronDown className="h-4 w-4 opacity-60" />
      </SelectPrimitives.Icon>
    </SelectPrimitives.Trigger>
  )
}

export function SelectContent({
  className,
  children,
  position = "popper",
  ...props
}: React.ComponentProps<typeof SelectPrimitives.Content>) {
  return (
    <SelectPrimitives.Portal>
      <SelectPrimitives.Content
        position={position}
        className={cn(
          "relative z-50 max-h-80 min-w-[8rem] overflow-hidden rounded-lg border border-white/10 bg-surface-raised text-foreground shadow-xl",
          position === "popper" && "translate-y-1",
          className,
        )}
        {...props}
      >
        <SelectPrimitives.Viewport className="p-1">{children}</SelectPrimitives.Viewport>
      </SelectPrimitives.Content>
    </SelectPrimitives.Portal>
  )
}

export function SelectItem({
  className,
  children,
  ...props
}: React.ComponentProps<typeof SelectPrimitives.Item>) {
  return (
    <SelectPrimitives.Item
      className={cn(
        "relative flex w-full cursor-pointer select-none items-center rounded-md py-1.5 pl-8 pr-2 text-sm outline-none hover:bg-white/10 focus:bg-white/10 data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    >
      <span className="absolute left-2 flex h-3.5 w-3.5 items-center justify-center">
        <SelectPrimitives.ItemIndicator>
          <Check className="h-4 w-4" />
        </SelectPrimitives.ItemIndicator>
      </span>
      <SelectPrimitives.ItemText>{children}</SelectPrimitives.ItemText>
    </SelectPrimitives.Item>
  )
}

export function SelectLabel({
  className,
  ...props
}: React.ComponentProps<typeof SelectPrimitives.Label>) {
  return (
    <SelectPrimitives.Label
      className={cn("px-2 py-1.5 text-xs font-semibold text-white/60", className)}
      {...props}
    />
  )
}

export function SelectSeparator({
  className,
  ...props
}: React.ComponentProps<typeof SelectPrimitives.Separator>) {
  return (
    <SelectPrimitives.Separator
      className={cn("-mx-1 my-1 h-px bg-white/10", className)}
      {...props}
    />
  )
}
