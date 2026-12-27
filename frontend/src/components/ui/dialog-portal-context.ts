"use client";

import { createContext } from "react";

/**
 * The nearest modal panel element, provided by `DialogShell`. A Radix popover (e.g. the category
 * picker's Select) inside a custom focus-trap modal can be dismissed on its first click when its
 * content is portalled to `document.body` (outside the modal's focus/pointer boundary). Consumers
 * can read this and portal their content INTO the panel instead, so the popover stays within the
 * same interaction layer. `null` (the default, outside any DialogShell) means "portal to body".
 */
export const DialogPortalContainerContext = createContext<HTMLElement | null>(null);
