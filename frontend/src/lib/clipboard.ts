/**
 * COPY THAT ALSO WORKS WHERE THIS APP ACTUALLY RUNS.
 *
 * `navigator.clipboard` exists only in a SECURE CONTEXT — https, or localhost. Balance serves the
 * LAN over plain http on `EXPOSE_HOST:3000`, so on the machine the owner reads it from, the whole
 * `navigator.clipboard` object is undefined and a bare `.writeText()` throws on every click.
 * Nothing copied and nothing said so; on 127.0.0.1 — where a test or a harness looks — it worked
 * perfectly. Found twice: on the account chips, and again on 20 September 2026 on the Enable
 * Banking address, which is why this now lives in one place.
 *
 * The fallback is the pre-clipboard-API trick: a hidden textarea, `select()`, `execCommand`. It is
 * deprecated and it is the only thing that works on a non-secure origin, which is not an edge case
 * here but the normal way this app is used.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the textarea
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    // Off-screen rather than `display:none`: a hidden element cannot be selected.
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}
