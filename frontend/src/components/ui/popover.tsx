"use client";

import * as React from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";

import { cn } from "@/lib/utils";

const Popover = PopoverPrimitive.Root;
const PopoverTrigger = PopoverPrimitive.Trigger;
/** What the panel hangs from when that is not its trigger: a row the trigger sits in. */
const PopoverAnchor = PopoverPrimitive.Anchor;

const PopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Content> & {
    /**
     * Drop the box and bring your own.
     *
     * A panel that is its OWN designed object — the figure-provenance card, whose delivery fixes
     * its padding, its radius, its arrow and its motion — would otherwise have to override six of
     * the decisions below, and `cn` here joins rather than merges, so which of two competing
     * utilities wins is decided by stylesheet order rather than by the call site. Overriding half
     * a box is how a panel ends up almost right in one theme. What it keeps is the part that is
     * not a look: the portal, the collision padding, the token scope and the stacking.
     */
    bare?: boolean;
  }
>(
  (
    { className, align = "center", sideOffset = 8, collisionPadding = 16, bare = false, ...props },
    ref,
  ) => (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content
        ref={ref}
        align={align}
        sideOffset={sideOffset}
        collisionPadding={collisionPadding}
        className={cn(
          // Every floating panel in the design measures radius 16 and --sh-over: the period picker,
          // the notifications panel and the copilot all three. `rounded-xl` was 12 and `shadow-lg`
          // a generic Tailwind stack, so a popover read as a smaller, harder object than the panels
          // it sits among. `border-card` rather than `border`: in dark the two differ, and a panel
          // on card ground that takes --c-border draws a heavier hairline than any card.
          //
          // R26 — THE GROUND, and it is the shadow that decides. This panel already carried
          // --shadow-overlay while standing on --c-bg-surface: ground out of one set, shadow out of
          // the other. Dark settles it — there the overlay shadow is black on near-black and does
          // almost nothing, so a panel on the card ground has NO signal at all that it floats, and
          // #1F2731 against #151A20 is the whole separation. Two of her five surfaces resolve
          // through this one component: the notifications panel and the reliability popover.
          // `op-overlay` comes with it — the tokens defined against a card point the wrong way on
          // a ground that is lighter than every card in dark.
          "op-overlay z-[95] text-text-primary outline-none",
          !bare &&
            "w-72 rounded-[16px] border border-[color:rgb(var(--card-line))] bg-bg-overlay p-3 shadow-overlay",
          !bare && "data-[state=open]:animate-in data-[state=closed]:animate-out",
          !bare && "data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
          !bare && "data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95",
          !bare && "data-[side=bottom]:slide-in-from-top-1 data-[side=top]:slide-in-from-bottom-1",
          className,
        )}
        {...props}
      />
    </PopoverPrimitive.Portal>
  ),
);
PopoverContent.displayName = PopoverPrimitive.Content.displayName;

export { Popover, PopoverAnchor, PopoverTrigger, PopoverContent };
