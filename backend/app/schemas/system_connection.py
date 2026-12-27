"""What the installer chose for how this box is reached, as Settings -> System reads it (#1814)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConnectionCertificate(BaseModel):
    """The dashboard's own certificate, read from the file `TLS_CERT_FILE` names."""

    file: str = Field(..., description="The path `TLS_CERT_FILE` names in backend/.env.")
    readable: bool = Field(
        ...,
        description="False when the file is missing, cannot be read or holds no PEM certificate; "
        "names and expires_on are then empty.",
    )
    names: list[str] = Field(..., description="The DNS names the certificate is issued for.")
    expires_on: date | None = Field(..., description="The day (UTC) the certificate stops being valid.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "file": "/etc/balance/tls/server.crt",
                "readable": True,
                "names": ["balance.local"],
                "expires_on": "2027-11-02",
            }
        }
    )


class SystemConnection(BaseModel):
    """How visitors reach this installation, who does HTTPS, and which name passkeys work under."""

    reach: Literal["direct", "proxy"] = Field(
        ...,
        description="`proxy` when TRUSTED_PROXY_IPS lists an address outside this machine, else `direct`.",
    )
    proxies: list[str] = Field(
        ..., description="The TRUSTED_PROXY_IPS entries outside this machine, in the order written."
    )
    https: Literal["local", "proxy", "none"] = Field(
        ...,
        description="`local` when TLS_CERT_FILE names a certificate (this installation serves "
        "HTTPS); otherwise `proxy` when there is a proxy outside this machine, else `none`.",
    )
    certificate: ConnectionCertificate | None = Field(
        ..., description="The certificate TLS_CERT_FILE names; null unless https is `local`."
    )
    passkey_name: str = Field(
        ...,
        description="WEBAUTHN_RP_ID as a passkey ceremony reads it, without spaces and in lower "
        "case; empty when the name is derived from the address each visit comes in on.",
    )
    visit_name: str = Field(
        ...,
        description="The host this visit came in on, as a passkey registered now would be bound to "
        "it with no name configured. Empty when the request names no host.",
    )
    passkey_count: int = Field(..., description="How many passkeys are registered.")
    passkey_name_mismatch: bool = Field(
        ...,
        description="True when passkeys exist, a name is configured, and visit_name is not the host "
        "a passkey ceremony accepts: the host of WEBAUTHN_ORIGIN when that is set (the name or one "
        "below it), else the name itself. A passkey cannot sign in from this address. Always false "
        "without a configured name, because the name a passkey was registered under is not stored.",
    )
    passkey_notice: Literal["past_the_proxy", "mismatch", "cannot_add"] | None = Field(
        ...,
        description="What Settings -> System says about passkeys on this visit (#2083). "
        "`past_the_proxy`: this machine is behind a proxy and the visit did not come through it, so "
        "no passkey is added here (the registration refuses it), unless the visit is on the name "
        "a passkey gets through the proxy: the configured one on its origin, or else a name on an "
        "operator's certificate (#2166); before the other two. `mismatch`: "
        "as passkey_name_mismatch. `cannot_add`: a configured name that does not fit this visit, "
        "with no passkeys yet, so none can be added here. Null otherwise.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "reach": "direct",
                "proxies": [],
                "https": "local",
                "certificate": {
                    "file": "/etc/balance/tls/server.crt",
                    "readable": True,
                    "names": ["balance.local"],
                    "expires_on": "2027-11-02",
                },
                "passkey_name": "balance.local",
                "visit_name": "balance.local",
                "passkey_count": 1,
                "passkey_name_mismatch": False,
                "passkey_notice": None,
            }
        }
    )
