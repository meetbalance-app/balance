"use client";

import type { ConnectionCertificate, SystemConnection } from "@/lib/types";
import { useT } from "@/lib/i18n/context";
import { formatDate } from "@/lib/utils";

const isStrings = (v: unknown): v is string[] =>
  Array.isArray(v) && v.every((item) => typeof item === "string");

function isCertificate(v: unknown): v is ConnectionCertificate {
  if (typeof v !== "object" || v === null) return false;
  const c = v as Record<string, unknown>;
  return (
    typeof c.file === "string" &&
    typeof c.readable === "boolean" &&
    isStrings(c.names) &&
    (c.expires_on === null || typeof c.expires_on === "string")
  );
}

/** The answer when it has the shape these rows read; anything else reads as not read (#1788). */
function readConnection(data: unknown): SystemConnection | null {
  if (typeof data !== "object" || data === null || Array.isArray(data)) return null;
  const c = data as Record<string, unknown>;
  const ok =
    (c.reach === "direct" || c.reach === "proxy") &&
    isStrings(c.proxies) &&
    (c.https === "local" || c.https === "proxy" || c.https === "none") &&
    (c.certificate === null || isCertificate(c.certificate)) &&
    typeof c.passkey_name === "string" &&
    typeof c.visit_name === "string" &&
    typeof c.passkey_count === "number" &&
    typeof c.passkey_name_mismatch === "boolean" &&
    (c.passkey_notice === null ||
      c.passkey_notice === "past_the_proxy" ||
      c.passkey_notice === "mismatch" ||
      c.passkey_notice === "cannot_add");
  return ok ? (c as unknown as SystemConnection) : null;
}

/**
 * WHAT THE INSTALLER CHOSE (#1814): how you reach Balance, who does HTTPS, the passkey name and how
 * many passkeys there are — so the operator sees it without reading `.env`. The same rows as the
 * facts above; a read that failed or answered another shape draws their dash, and no warning.
 *
 * What it says about passkeys is the server's `passkey_notice`, never worked out here (#2083): behind
 * a proxy on the box's own address a calm notice, before a configured name that does not fit this
 * visit, which warns. Without a configured name nothing is said about the name.
 */
export function ConnectionFacts({ data }: { data: unknown }) {
  const t = useT();
  const c = readConnection(data);
  const cert = c?.certificate;
  const dash = "—";

  let https = dash;
  if (c?.https === "proxy") https = t("settings.system.httpsProxy");
  else if (c?.https === "none") https = t("settings.system.httpsNone");
  else if (c?.https === "local" && cert && !cert.readable)
    https = t("settings.system.httpsLocalUnreadable", { file: cert.file });
  else if (c?.https === "local" && cert) {
    const date = formatDate(cert.expires_on);
    https =
      cert.names.length > 0
        ? t("settings.system.httpsLocal", { names: cert.names.join(", "), date })
        : t("settings.system.httpsLocalNoNames", { date });
  }

  const facts: [string, string][] = [
    [
      t("settings.system.reach"),
      !c
        ? dash
        : c.reach === "proxy"
          ? t("settings.system.reachProxy", { proxies: c.proxies.join(", ") })
          : t("settings.system.reachDirect"),
    ],
    [t("settings.system.https"), https],
    [
      t("settings.system.passkeyName"),
      !c
        ? dash
        : c.passkey_name
          ? t("settings.system.passkeyNameSet", { name: c.passkey_name })
          : t("settings.system.passkeyNameDerived", { name: c.visit_name || dash }),
    ],
    [t("settings.system.passkeys"), c ? String(c.passkey_count) : dash],
  ];

  return (
    <div className="mt-[14px] flex flex-col gap-[10px] border-t border-border-soft pt-[14px]">
      {facts.map(([label, value]) => (
        <div key={label}>
          <div className="label-micro">{label}</div>
          <div className="text-sm font-medium text-text-primary mt-0.5 break-words">{value}</div>
        </div>
      ))}
      {c?.passkey_notice === "past_the_proxy" && (
        <div className="rounded-pill bg-bg-elevated px-3 py-2.5 text-xs text-text-secondary">
          {t("settings.system.passkeyPastTheProxy")}
        </div>
      )}
      {(c?.passkey_notice === "mismatch" || c?.passkey_notice === "cannot_add") && (
        <div className="rounded-pill bg-warn-soft px-3 py-2.5 text-xs text-warn">
          {t(
            c.passkey_notice === "mismatch"
              ? "settings.system.passkeyMismatch"
              : "settings.system.passkeyCannotAdd",
            { name: c.passkey_name, visit: c.visit_name },
          )}
        </div>
      )}
    </div>
  );
}
