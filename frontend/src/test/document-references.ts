/**
 * Everything a document asks for outside itself (#2250).
 *
 * A hosted installation prints on a renderer that refuses such a document with `external_reference`.
 * This is the app's own reading of the same rule, so a regression shows in a test and not as a 400
 * in production: a `src`, `srcset`, `poster` or `data` that is not `data:`, an `href` on anything
 * but a link a reader clicks (`<a>`) or a fragment, a `url()` that is not `data:` or a fragment, an
 * `@import`, a `<link>`, a refresh, and the frames and objects a report never holds.
 */
export function referencesOutside(html: string): string[] {
  const found: string[] = [];
  const inline = (value: string) => /^\s*data:/i.test(value) || value.trim().startsWith("#");
  for (const tag of html.matchAll(
    /<([a-z][^\s/>]*)((?:\s+[^\s"'=/>]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*)\s*\/?>/gi,
  )) {
    const name = tag[1]!.toLowerCase();
    if (["link", "iframe", "frame", "object", "embed", "portal"].includes(name)) {
      found.push(`<${name}>`);
    }
    for (const attribute of (tag[2] ?? "").matchAll(
      /([^\s"'=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g,
    )) {
      const key = attribute[1]!.toLowerCase();
      const value = attribute[2] ?? attribute[3] ?? attribute[4] ?? "";
      if (["src", "srcset", "poster", "data", "background", "action", "formaction"].includes(key)) {
        if (!inline(value)) found.push(`${name} ${key}=${value}`);
      }
      if ((key === "href" || key === "xlink:href") && name !== "a" && !inline(value)) {
        found.push(`${name} ${key}=${value}`);
      }
      if (key === "http-equiv" && value.toLowerCase() === "refresh") found.push("meta refresh");
    }
  }
  /* CRUDER THAN THE REWRITER ON PURPOSE: a check that parsed CSS the way `selfContainedCss` does
     could not see what that parser misses. Every `url(` must open straight onto `data:` or a
     fragment, and an `@import` of any spelling counts. */
  for (const url of html.matchAll(/url\(\s*["']?\s*([^\s"')]{0,40})/gi)) {
    if (!/^(?:data:|#)/i.test(url[1] ?? "")) found.push(`url(${url[1]}`);
  }
  for (const rule of html.matchAll(/@import\b.{0,40}/gi)) found.push(rule[0]);
  return found;
}
