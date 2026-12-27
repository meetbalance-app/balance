/**
 * WHETHER THIS VISIT IS PAST THE PROXY (#2083): the box sits behind a proxy and this visit came in
 * on its own address, where a passkey would belong to that address and the backend refuses to add
 * one. Read off Settings → System's answer; no answer, or any other, leaves the offer as it was.
 */
export function pastTheProxy(connection: unknown): boolean {
  return (
    typeof connection === "object" &&
    connection !== null &&
    (connection as { passkey_notice?: unknown }).passkey_notice === "past_the_proxy"
  );
}

/** Why no passkey can be added on this visit, or null (#2166): past the proxy, or `cannot_add`, a
 *  configured name this visit does not fit while there is none yet, where the browser refuses it. */
export function passkeyRefusedHere(connection: unknown): "past_the_proxy" | "cannot_add" | null {
  if (pastTheProxy(connection)) return "past_the_proxy";
  const notice =
    typeof connection === "object" && connection !== null
      ? (connection as { passkey_notice?: unknown }).passkey_notice
      : null;
  return notice === "cannot_add" ? "cannot_add" : null;
}
