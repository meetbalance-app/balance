/* Optional Umami analytics on the public landing. OFF unless BOTH build-time variables are set
   (landing/.env.example); a self-hosted install never sets them, so nothing loads and nothing
   phones home. The tag is added from here rather than written into index.html so that a build
   without the variables carries no trace of it.

   NEVER UNDER A DRIVER. The build-time prerender (scripts/prerender.mjs) captures
   document.documentElement.outerHTML from Playwright and writes it back into dist/, so a tag
   injected in that browser would be baked into the HTML — and every real visit would then count
   twice, once from the baked tag and once from this code. `navigator.webdriver` is that browser;
   the querySelector is the second half of the same rule, for a page that already carries the tag. */
export function loadUmami(): void {
  /* Member access, not a destructure: Vite replaces `import.meta.env.VITE_X` with the literal at
     build time, so with nothing set this whole branch is `undefined && …` and the minifier drops
     it — measured 12 September 2026: the destructured form left the variable names AND the
     `data-website-id` selector in the env-less bundle. */
  if (import.meta.env.VITE_UMAMI_SRC && import.meta.env.VITE_UMAMI_ID && !navigator.webdriver
      && !document.querySelector('script[data-website-id]')) {
    const s = document.createElement('script');
    s.defer = true;
    s.src = import.meta.env.VITE_UMAMI_SRC;
    s.dataset.websiteId = import.meta.env.VITE_UMAMI_ID;
    document.head.appendChild(s);
  }
}
