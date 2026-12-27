/// <reference types="vite/client" />

interface ImportMetaEnv {
  /* Optional Umami analytics (src/umami.ts); both stay unset on a self-hosted install. */
  readonly VITE_UMAMI_SRC?: string;
  readonly VITE_UMAMI_ID?: string;
}
