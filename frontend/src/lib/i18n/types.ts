/**
 * i18n core types.
 * EN is the source language; the Messages shape is derived from the en dictionary
 * (all locales share the same keys, enforced by i18n:check).
 */
import type en from "./messages/en.json";

/** Full messages shape, derived from the en source. */
export type Messages = typeof en;

/** Variables for interpolation in a message ({name} → value). */
export type TVars = Record<string, string | number>;
