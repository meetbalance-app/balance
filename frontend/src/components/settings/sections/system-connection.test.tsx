/**
 * Settings → System says what the installer chose (#1814): how you reach Balance, who does HTTPS,
 * the passkey name and how many passkeys there are — and, only when a configured name does not fit
 * the address of this visit while passkeys exist, why a passkey cannot sign in from here. An answer
 * that failed or came in another shape reads as the panel's other facts do when they cannot be
 * read: a dash, and no warning.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SystemConnection } from "@/lib/types";
import { formatDate } from "@/lib/utils";

let connection: { data: unknown; isError: boolean } = { data: undefined, isError: false };

vi.mock("@/hooks/use-api", () => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  return {
    useSystemVersion: stub,
    useSystemHealth: stub,
    useSyncStatus: stub,
    useFxRates: stub,
    useFxRefresh: stub,
    useDownloadOnlineBackup: stub,
    useRestartBackend: stub,
    useUpdateCheck: stub,
    useUpdateStatus: stub,
    useApplyUpdate: stub,
    useRestoreBackup: stub,
    useSystemConnection: () => connection,
    useRecoveryKeyStatus: stub,
    useMakeRecoveryKey: stub,
    useSystemConfig: stub,
    useEraseRequest: stub,
    useRequestErase: stub,
  };
});

import { SystemSection } from "./system";

const PRODUCTION: SystemConnection = {
  reach: "proxy",
  proxies: ["192.0.2.10"],
  https: "proxy",
  certificate: null,
  passkey_name: "",
  visit_name: "balance.example.com",
  passkey_count: 1,
  passkey_name_mismatch: false,
  passkey_notice: null,
};

const LOCAL: SystemConnection = {
  reach: "direct",
  proxies: [],
  https: "local",
  certificate: {
    file: "/etc/balance/tls/server.crt",
    readable: true,
    names: ["balance.local", "balance"],
    expires_on: "2027-11-02",
  },
  passkey_name: "balance.local",
  visit_name: "balance.local",
  passkey_count: 2,
  passkey_name_mismatch: false,
  passkey_notice: null,
};

function answer(data: unknown, isError = false) {
  connection = { data, isError };
  return render(<SystemSection />);
}

function row(label: string): HTMLElement {
  const labelEl = screen.getByText(label);
  return labelEl.parentElement as HTMLElement;
}

const MISMATCH = /A passkey cannot sign in from this address/;
const PAST_THE_PROXY = "Passkeys work through your own domain, not through this address.";
const CANNOT_ADD = /A passkey cannot be added from this address/;

beforeEach(() => {
  connection = { data: undefined, isError: false };
});

describe("how you reach it", () => {
  it("says directly when no proxy outside this machine is listed", () => {
    answer(LOCAL);
    expect(row("How you reach it")).toHaveTextContent("Directly");
  });

  it("names the proxy's addresses", () => {
    answer({ ...PRODUCTION, proxies: ["192.0.2.10", "fd00::1"] });
    expect(row("How you reach it")).toHaveTextContent("Through a proxy at 192.0.2.10, fd00::1");
  });
});

describe("who does HTTPS", () => {
  it("this installation, with the names on its certificate and the day it expires", () => {
    answer(LOCAL);
    expect(row("Who does HTTPS")).toHaveTextContent(
      `This installation, with its own certificate for balance.local, balance, valid until ${formatDate("2027-11-02")}`,
    );
  });

  it("this installation, with a certificate that names no host", () => {
    answer({ ...LOCAL, certificate: { ...LOCAL.certificate!, names: [] } });
    expect(row("Who does HTTPS")).toHaveTextContent(
      `This installation, with its own certificate, valid until ${formatDate("2027-11-02")}`,
    );
  });

  it("this installation, and says when its certificate could not be read", () => {
    answer({
      ...LOCAL,
      certificate: {
        file: "/etc/balance/tls/server.crt",
        readable: false,
        names: [],
        expires_on: null,
      },
    });
    expect(row("Who does HTTPS")).toHaveTextContent(
      "This installation, but its certificate at /etc/balance/tls/server.crt could not be read",
    );
  });

  it("the proxy", () => {
    answer(PRODUCTION);
    expect(row("Who does HTTPS")).toHaveTextContent("The proxy");
  });

  it("nobody", () => {
    answer({ ...PRODUCTION, reach: "direct", proxies: [], https: "none" });
    expect(row("Who does HTTPS")).toHaveTextContent("Nobody: plain HTTP");
  });
});

describe("the passkey name", () => {
  it("the configured name, and the count", () => {
    answer(LOCAL);
    expect(row("Passkey name")).toHaveTextContent("balance.local, as configured");
    expect(row("Passkeys")).toHaveTextContent("2");
  });

  it("derived from the address, with this visit's name", () => {
    answer(PRODUCTION);
    expect(row("Passkey name")).toHaveTextContent(
      "Derived from the address you come in on: balance.example.com on this visit",
    );
    expect(row("Passkeys")).toHaveTextContent("1");
    expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
  });
});

describe("the warning", () => {
  it("says why a passkey cannot sign in when the configured name does not fit this visit", () => {
    answer({
      ...LOCAL,
      visit_name: "balance.lan",
      passkey_name_mismatch: true,
      passkey_notice: "mismatch",
    });
    expect(screen.getByText(MISMATCH)).toHaveTextContent(
      "A passkey cannot sign in from this address. Your passkeys are set up for balance.local, and this visit comes in on balance.lan. A passkey signs in only on the address WEBAUTHN_ORIGIN names, or on balance.local itself when that setting is empty.",
    );
  });

  it("is not there when the server says the name fits", () => {
    answer({ ...LOCAL, visit_name: "balance.lan", passkey_name_mismatch: false });
    expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
  });
});

/* The table of #2083, one test per row: what the panel says about passkeys on this visit is the
   server's `passkey_notice`, and the box's own address behind a proxy goes before rows 4 and 5. */
describe("the passkey table of #2083", () => {
  const nothingSaid = () => {
    expect(screen.queryByText(PAST_THE_PROXY)).not.toBeInTheDocument();
    expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
    expect(screen.queryByText(CANNOT_ADD)).not.toBeInTheDocument();
  };

  it("row 1: behind a proxy, through your domain, an empty name is this visit's", () => {
    answer(PRODUCTION);
    expect(row("Passkey name")).toHaveTextContent(
      "Derived from the address you come in on: balance.example.com on this visit",
    );
    nothingSaid();
  });

  it.each([
    ["an empty name", "", false],
    ["a name that does not fit, with passkeys", "home.local", true],
  ])(
    "row 2: behind a proxy, on the LAN address, %s: the calm notice and nothing else",
    (_name, passkeyName, mismatch) => {
      answer({
        ...PRODUCTION,
        passkey_name: passkeyName,
        visit_name: "192.0.2.35",
        passkey_name_mismatch: mismatch,
        passkey_notice: "past_the_proxy",
      });
      const notice = screen.getByText(PAST_THE_PROXY);
      expect(notice.className).not.toMatch(/warn|danger|expense/);
      expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
      expect(screen.queryByText(CANNOT_ADD)).not.toBeInTheDocument();
    },
  );

  it("row 3: a configured name that fits says nothing", () => {
    answer(LOCAL);
    nothingSaid();
  });

  it("row 4: a configured name that does not fit, with passkeys, is the mismatch warning", () => {
    answer({
      ...LOCAL,
      visit_name: "balance.lan",
      passkey_name_mismatch: true,
      passkey_notice: "mismatch",
    });
    expect(screen.getByText(MISMATCH).className).toMatch(/warn/);
    expect(screen.queryByText(PAST_THE_PROXY)).not.toBeInTheDocument();
    expect(screen.queryByText(CANNOT_ADD)).not.toBeInTheDocument();
  });

  it("row 5: a configured name that does not fit, with no passkeys, warns that none can be added here", () => {
    answer({
      ...PRODUCTION,
      passkey_name: "home.local",
      visit_name: "balance.example.com",
      passkey_count: 0,
      passkey_notice: "cannot_add",
    });
    const warning = screen.getByText(CANNOT_ADD);
    expect(warning).toHaveTextContent(
      "A passkey cannot be added from this address. The passkey name is home.local, and this visit comes in on balance.example.com. A passkey is added only on the address WEBAUTHN_ORIGIN names, or on home.local itself when that setting is empty.",
    );
    expect(warning.className).toMatch(/warn/);
    expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
  });
});

describe("an answer that cannot be read", () => {
  const unreadable: [string, unknown, boolean][] = [
    ["a failed read", undefined, true],
    ["a list", [PRODUCTION], false],
    ["an object of another shape", { reach: "sideways", proxies: "192.0.2.10" }, false],
    ["a certificate of another shape", { ...LOCAL, certificate: { file: 3 } }, false],
    ["a mismatch flag that is not a boolean", { ...LOCAL, passkey_name_mismatch: "yes" }, false],
    ["a notice of another kind", { ...LOCAL, passkey_notice: "loud" }, false],
  ];

  it.each(unreadable)("%s shows the dash in every row and no warning", (_name, data, isError) => {
    answer(data, isError);
    for (const label of ["How you reach it", "Who does HTTPS", "Passkey name", "Passkeys"]) {
      expect(row(label)).toHaveTextContent("—");
    }
    expect(screen.queryByText(MISMATCH)).not.toBeInTheDocument();
    expect(screen.queryByText(PAST_THE_PROXY)).not.toBeInTheDocument();
    expect(screen.queryByText(/undefined|\[object Object\]/)).not.toBeInTheDocument();
  });
});
