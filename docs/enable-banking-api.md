# Enable Banking API — reference for Balance

> Source: https://enablebanking.com/docs/api/reference/ (fetched 2026-06-01).
> This summary includes only the endpoints and schema fields that Balance uses for the
> Account Information Service (AIS). The Payment Initiation Service (PIS) is intentionally
> omitted because Balance does not hold a PISP licence and does not call any `/payments/*`
> endpoints.

## Base URL

```text
https://api.enablebanking.com
```

(Previously `api.tilisy.com`, now deprecated.)

## Authentication (JWT RS256)

Every request sends `Authorization: Bearer <JWT>`.

**JWT header:**

- `typ`: `JWT`
- `alg`: `RS256` (required; the only allowed value)
- `kid`: `<application_id>` (app ID from the Control Panel)

**JWT body:**

- `iss`: `enablebanking.com`
- `aud`: `api.enablebanking.com`
- `iat`: Unix timestamp (issue time)
- `exp`: Unix timestamp (expiration; max 86400 seconds in the future)

The JWT is signed with the private RSA key whose self-signed certificate was uploaded to the
Enable Banking Control Panel.

Balance settings that depend on this:

- `ENABLE_BANKING_APP_ID` → `kid`
- `ENABLE_BANKING_CERT_PATH` → PEM file with the signing private key
  (permissions must be `0600`; validated in `app/core/config.py`)

---

## AIS flow (account aggregation)

```text
GET  /aspsps              -> choose a bank
POST /auth                -> start authorisation and get redirect URL + auth_id
      ↓ PSU is redirected to the bank
      ↓ ASPSP redirects back to our redirect_url with ?code=...
POST /sessions            -> exchange `code` for `session_id` + accounts
GET  /sessions/{id}       -> status / valid_until
DELETE /sessions/{id}     -> revoke consent
GET  /accounts/{uid}/details
GET  /accounts/{uid}/balances
GET  /accounts/{uid}/transactions?date_from=...&date_to=...&continuation_key=...
```

---

## Endpoints

### `GET /aspsps`

List of banks (ASPSPs).

**Query parameters:**

| Name | Type | Description |
|------|------|-------------|
| `country` | string | ISO 3166 two-letter code, for example `NL` |
| `psu_type` | `business` / `personal` | |
| `service` | `AIS` / `PIS` | |
| `payment_type` | PaymentType enum | |

**Response:** `GetAspspsResponse` → `{ "aspsps": [ASPSPData, ...] }`

---

### `POST /auth` — start user authorisation

**Request** (`StartAuthorizationRequest`):

```json
{
  "access": { "valid_until": "2026-09-01T00:00:00+00:00" },
  "aspsp": { "name": "ING", "country": "NL" },
  "state": "<arbitrary-correlation-string>",
  "redirect_url": "https://your-app/callback",
  "psu_type": "personal",
  "auth_method": "...",            // optional
  "credentials": { ... },           // optional, only if auth_method is provided
  "credentials_autosubmit": true,   // optional
  "language": "nl",                // optional
  "psu_id": "<anonymised-id>"      // optional
}
```

`access.valid_until` must not exceed `now + maximum_consent_validity` from ASPSP metadata.
ASPSPs often require a minimum validity window. The session expires at the exact provided date;
ASPSP-side consent may remain valid longer.

**Response 200** (`StartAuthorizationResponse`):

```json
{
  "url": "https://tilisy.enablebanking.com/welcome?sessionid=...",
  "authorization_id": "<uuid>",
  "psu_id_hash": "..."
}
```

Send the PSU to `url`. After consent, the callback returns `?code=...&state=...` or
`?error=...&error_description=...`.

---

### `POST /sessions` — exchange the code

**Request** (`AuthorizeSessionRequest`):

```json
{ "code": "<from-callback-query>" }
```

**Response 200** (`AuthorizeSessionResponse`):

```json
{
  "session_id": "<uuid>",
  "accounts": [AccountResource, ...],
  "aspsp": { "name": "ING", "country": "NL" },
  "psu_type": "personal",
  "access": { "valid_until": "..." }
}
```

> This response contains the full `accounts` list once, including `uid`,
> `identification_hash`, and account details. The `uid` is only valid while the session stays
> in `AUTHORIZED`; once it expires, the user must re-authorise and new `uid` values are issued.

Balance stores `session_id`, `valid_until`, and `accounts[*].uid` primarily in the database
`enable_banking_sessions` and `enable_banking_session_accounts` tables (see
`app/services/session_store.py`).

`backend/data/eb_session.json` is only a bootstrap fallback for legacy installs. After the
migration, the runtime flow is DB-first.

---

### `GET /sessions/{session_id}` — session status

**Response 200** (`GetSessionResponse`):

```json
{
  "status": "AUTHORIZED",
  "accounts": ["<uid>", ...],
  "accounts_data": [{ "uid": "...", "identification_hash": "..." }],
  "aspsp": { ... },
  "psu_type": "personal",
  "access": { "valid_until": "..." },
  "created": "...",
  "authorized": "...",
  "closed": null
}
```

Session status enum: `PENDING_AUTHORIZATION`, `RETURNED_FROM_BANK`, `AUTHORIZED`,
`CANCELLED`, `INVALID`, `EXPIRED`, `REVOKED`, `CLOSED`.

---

### `DELETE /sessions/{session_id}` — revoke consent

Closes both our local session and, where possible, the bank-side consent.

**Response 200**:

```json
{ "message": "OK" }
```

PSU headers are optional (`Psu-Ip-Address`, `Psu-User-Agent`, and similar). Some ASPSPs
require them via `required_psu_headers` in `ASPSPData`.

---

### `GET /accounts/{account_id}/details`

`account_id` is the `uid` returned by `POST /sessions`.

**Response 200** (`AccountResource`):

```json
{
  "account_id": { "iban": "NL01..." },
  "all_account_ids": [{ "identification": "...", "scheme_name": "BBAN" }],
  "account_servicer": { "bic_fi": "...", "name": "..." },
  "name": "...",
  "details": "...",
  "usage": "PRIV",
  "cash_account_type": "CACC",
  "product": "...",
  "currency": "EUR",
  "psu_status": "...",
  "credit_limit": { "currency": "EUR", "amount": "1500.00" },
  "legal_age": true,
  "postal_address": { ... },
  "uid": "<same as account_id>",
  "identification_hash": "<stable across sessions>",
  "identification_hashes": ["..."]
}
```

`identification_hash` is stable across sessions and is the preferred field for matching an
account after re-authorisation. Do not use `uid` for that purpose.

---

### `GET /accounts/{account_id}/balances`

**Response 200** (`HalBalances`):

```json
{
  "balances": [
    {
      "name": "Booked balance",
      "balance_amount": { "currency": "EUR", "amount": "1234.56" },
      "balance_type": "CLBD",
      "last_change_date_time": "...",
      "reference_date": "2026-06-01",
      "last_committed_transaction": "<entry_reference>"
    }
  ]
}
```

Balance status enum (ISO 20022):

- `CLBD` — closing booked balance
- `CLAV` — closing available balance
- `ITBD` / `ITAV` — interim booked / available
- `OPBD` / `OPAV` — opening
- `XPCD` — expected (instant)
- `FWAV`, `INFO`, `OTHR`, `PRCD`, `VALU`

Balance ranks them `CLBD`, `ITBD`, `OPBD`, `CLAV`, `ITAV`, `OPAV`, `XPCD`, best first, and takes the best-ranked one that parses, in whatever order the bank lists them (#1612): a booked balance (closing, interim or opening) beats an available one, which can include a credit line. Some banks only provide `ITAV` during the day. The other types are taken only when none of these parses.

---

### `GET /accounts/{account_id}/transactions`

**Query parameters:**

| Name | Type | Description |
|------|------|-------------|
| `date_from` | date (`YYYY-MM-DD`) | inclusive, UTC |
| `date_to` | date | inclusive, UTC |
| `continuation_key` | string | returned by the previous response for pagination |
| `transaction_status` | `BOOK` / `PDNG` / `OTHR` / etc. | filter |
| `strategy` | `default` / `longest` | `longest` requests the longest historical window |

**Response 200** (`HalTransactions`):

```json
{
  "transactions": [Transaction, ...],
  "continuation_key": "..."  // null when there are no more pages
}
```

Pagination: keep calling with `continuation_key` until `null`. That key is valid only for the
same session.

#### `Transaction` schema (the fields Balance uses)

```jsonc
{
  "entry_reference": "5561990681",     // unique + stable per account
  "merchant_category_code": "5411",    // ISO 18245 MCC
  "transaction_amount": { "currency": "EUR", "amount": "-52.40" },
  "credit_debit_indicator": "DBIT",    // CRDT = income, DBIT = expense
  "status": "BOOK",                    // BOOK | PDNG | HOLD | CNCL | RJCT | SCHD | OTHR
  "booking_date": "2026-05-30",
  "value_date": "2026-05-30",
  "transaction_date": "2026-05-29",    // card purchase date; CT acquiring date
  "creditor": { "name": "Albert Heijn B.V.", "postal_address": { ... } },
  "creditor_account": { "iban": "NL12RABO..." },
  "debtor": { "name": "...", ... },
  "debtor_account": { "iban": "NL01ING..." },
  "remittance_information": ["Thank you for your purchase", "RF07..."],
  "reference_number": "RF07...",       // structured ISO 11649 / local reference
  "reference_number_schema": "INTL",   // BERF | FIRF | INTL | NORF | SDDM | SEBG
  "bank_transaction_code": { "code": "12", "sub_code": "32", "description": "..." },
  "balance_after_transaction": { "currency": "EUR", "amount": "1182.16" },
  "exchange_rate": { ... },             // only for FX
  "note": null,                         // PSU-internal note
  "transaction_id": "..."              // used for /transactions/{transaction_id}
}
```

**Important for Balance:**

- `entry_reference` is unique per account and stable; use it together with `account_id` as the
  primary identifier (it is not globally unique).
- `transaction_amount.amount` is a string with `.` as decimal separator. Balance parses it to
  `float` for the current implementation.
- `credit_debit_indicator` defines the sign: `CRDT` is stored as positive, `DBIT` as negative.
- `counterparty_iban` is taken from `creditor_account.iban` for DBIT transactions or
  `debtor_account.iban` for CRDT transactions.
- `description` is built from `remittance_information.join(" ")`.
- `status` is read (#1455, #1606). `BOOK`, or no status, is a booking. `PDNG` and `HOLD` are not
  booked yet: the bank may book such a row later under another `entry_reference`, often for
  another amount, or drop it. Once the bank no longer lists it inside the window it was asked
  about, it is hidden (`duplicate_of_id`, reversible): behind the booked row that replaces it, or
  as its own survivor when none does, and it stands again if the bank lists it again. The
  incremental `date_from` reaches back to the oldest such row still standing, at most 89 days.
  `RJCT` and `CNCL` rows, payments the bank did not carry out, are not stored. `SCHD` and `OTHR`
  are stored as bookings. Balance never passes `transaction_status`, so every status arrives.
  The sync still deletes nothing.

---

### `GET /accounts/{account_id}/transactions/{transaction_id}`

Single transaction detail. The schema matches the transaction list response. Only call this when
`transaction_id` is present in the list response.

---

## ASPSP metadata — `ASPSPData` (important subset)

```jsonc
{
  "name": "ING",
  "country": "NL",
  "bic": "INGBNL2A",
  "logo": "https://enablebanking.com/brands/NL/ING/",
  "psu_types": ["personal", "business"],
  "auth_methods": [
    {
      "name": "MTA",
      "approach": "REDIRECT",         // REDIRECT | DECOUPLED | EMBEDDED
      "psu_type": "personal",
      "credentials": [Credential, ...],
      "hidden_method": false
    }
  ],
  "maximum_consent_validity": 7776000,  // seconds (= 90 days for ING NL)
  "beta": false,
  "required_psu_headers": ["Psu-Ip-Address"],
  "payments": [ResponsePaymentType, ...],  // PIS only, ignored here
  "group": { "name": "...", "logo": "..." }
}
```

`maximum_consent_validity` defines how far in the future you may set `access.valid_until`.
ING NL is 90 days; Rabobank NL is 180 days. The dashboard shows a consent warning from 35 days
before expiry; the daily scheduled check logs a warning from 7 days and an error once the
session is expired.

---

## Error responses

All endpoints return an error object in this form:

```json
{
  "message": "Required PSU header is not provided",
  "code": 422,
  "error": "PSU_HEADER_NOT_PROVIDED",
  "detail": "PSU header psuIpAddress is not provided"
}
```

Error codes relevant to Balance:

- `ASPSP_RATE_LIMIT_EXCEEDED` — backoff is required.
- `ASPSP_TIMEOUT` — retryable.
- `ASPSP_ERROR` — generic ASPSP error; log and skip the account.
- `EXPIRED_SESSION`, `REVOKED_SESSION`, `CLOSED_SESSION` — re-authorisation is required.
- `WRONG_DATE_INTERVAL`, `DATE_FROM_IN_FUTURE` — validation failures on our side.
- `WRONG_CONTINUATION_KEY` — the session expired during pagination.
- `PSU_HEADER_NOT_PROVIDED` — add the required PSU headers.

HTTP status codes: `200`, `400`, `401`, `403`, `404`, `408`, `422`, `429`, `500`.

Our retry configuration (`app/services/enable_banking.py`):

- retry on `429`, `500`, `502`, `503`, `504`
- max 3 retries, exponential backoff with a 0.5 second base and jitter
- respect `Retry-After` when present, up to 30 seconds per retry; an unreadable value takes the backoff

---

## Sandbox

Per ASPSP, sandbox accounts are available in `ASPSPData.sandbox.users`:

```json
{ "users": [{ "username": "...", "password": "...", "otp": "123456" }] }
```

`ENVIRONMENT=SANDBOX` on the Control Panel app determines which environment the client talks to.

---

## Webhooks (PIS only — not used here)

For AIS there are no status webhooks. Poll `GET /sessions/{id}` to detect expiry or revocation.

---

## Current sync flow (reference)

`backend/app/services/sync_service.py::sync_all_accounts`:

1. For each session in `enable_banking_sessions` with `status=AUTHORIZED` and `valid_until > now`:
   1. `GET /sessions/{id}` → verify status, skip if not `AUTHORIZED`.
   2. For each `accounts[*].uid` (an account the reader closed, `Account.closed_on`, is asked neither its balance nor its transactions, #1078):
      1. `GET /accounts/{uid}/balances` → take the best-ranked balance type (`CLBD` first, see above) → upsert `Account.balance`.
      2. `GET /accounts/{uid}/transactions?date_from=<last_sync-7d>` → iterate with
         `continuation_key` → upsert `Transaction` by `entry_reference`.
      3. Commit a checkpoint per account.
      4. On error: log in `_account_errors[uid]`, continue with the next account.
2. `match_internal_transfers()`
3. `recategorize_all()`
4. `record_net_worth_snapshot()` using `today_local()` (the installation's timezone)

---

## Known bank-specific limitations

### Bunq — credit card accounts return 0 accounts after OAuth

**Symptom:** After a successful OAuth flow with bunq, the callback receives
`session_id` + `accounts: []` (empty list). The dashboard shows the session as
connected but with no accounts.

**Root cause:** The Enable Banking spec states: *"A mismatch between the provided
psu_type and the PSU's actual account type can result in authorization failures or
the inability to see expected accounts."* Our `POST /auth` call hardcoded
`psu_type: "personal"`, which was not configurable. Bunq credit card products may
be classified under `"business"` at the ASPSP connector level, causing the session
to return an empty accounts list.

**Fix (implemented):** The `psu_type` parameter is now configurable:

- Backend: `GET /sync/connect?psu_type=business` passes it to `POST /auth`.
- Frontend: The "Link bank" dialog shows a **Personal / Business** toggle so users
  can try `business` if no accounts appear after the initial `personal` connection.

**If accounts are still empty after trying both psu_types:**

1. Contact Enable Banking support to ask whether bunq AIS covers credit accounts
   and if a separate consent flow is needed.
2. The bunq credit card may simply not be available via the Enable Banking
   AIS connector at this time.
