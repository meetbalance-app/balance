# Locked out

Balance is single-user and self-hosted, so there is no "forgot password" email and no support
desk — but there is always a way back in, ending at the machine itself. Work down this ladder;
each rung assumes the ones above it didn't apply.

## "Account locked" (HTTP 423)

Five wrong 2FA codes after a correct password lock the account for 15 minutes. It is purely a
time lock: wait it out — nothing needs resetting, no restart required. Both numbers are
configurable (`LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_MINUTES`).

One thing to know: the failed-attempt counter resets on a successful **password** sign-in (with
a valid TOTP or recovery code), a finished setup wizard or the host-side reset below — not on a
passkey login. A lock that has run out starts the count again: the first wrong attempt after the
wait is the first of a new run of five, not a new lock. A wrong current password or code under
**Change password** in the account menu counts too.

A wrong password at sign-in does not count toward the lock: it counts against the address it came
from, so someone who knows or guesses your username cannot lock you out, and the answer cannot tell
them whether the name was right. After three wrong passwords (half the limit, rounded up) that
address alone is refused with *Too many attempts* (HTTP 429) for the same 15 minutes. Every other
address, and a passkey, still signs in. A wrong username counts against the address the same way,
with the same answer, and the right password ends that address's count. The count is kept in the backend's memory, so a restart
clears it. The address is the visitor's as
`TRUSTED_PROXY_IPS` lets the backend see it: behind a reverse proxy missing from that list, every
visitor is the proxy and they share one count.

Separately, more than 10 login attempts within a minute from one address get rate-limited
(HTTP 429). That one clears within a minute on its own.

### "Sign-in with a password is busy" (HTTP 429)

Wrong passwords and wrong usernames from many networks together are counted too. Five are checked
at once; after that Balance checks at most one password at a time, one per interval of 1 second
doubling up to 10, yours with the right password included. A sign-in waits up to 10 seconds for
its turn; when the turns are booked further ahead it is answered *Sign-in with a password is busy*
at once. That is the price of keeping a guesser with many addresses down to one guess per
interval: while it lasts, **sign in with your passkey or a reset link**, which are never held
up. A browser you completed a sign-in on before keeps password sign-in too: it holds a signed
device cookie that gives it a lane of its own (five sign-ins per fifteen minutes). A new
password, or signing out everywhere, ends those lanes; the browser you use a reset link in gets
one for the new password. Without a passkey, wait for a quiet spell or ask for a reset link. One network adds at most
three to the count and then gets one check per 10 seconds of its own, a completed sign-in or
fifteen quiet minutes starts it again, and only two
password sign-ins from one network run at once (one more is answered *Too many sign-ins at once*).
Every refusal writes a `login_global_brake` line to the backend's log, so a guess run shows there
and in the activity log's Access kind.

## 2FA codes are "wrong" but you're sure they're right

Three innocent explanations before you reach for recovery:

- After 3 wrong 2FA entries (or 5 minutes on the 2FA screen) the login challenge expires and
  even a correct code fails — go back and re-enter your password to get a fresh challenge.
- A TOTP code is single-use: signing in twice quickly with the same code fails the second time.
  Wait for the next code.
- TOTP is time-based. If the phone's clock drifts more than ~30 seconds, codes stop matching —
  enable automatic time sync on the phone.

## Lost the authenticator, have recovery codes

Sign in normally with your password, and on the 2FA step choose the recovery-code option
instead of a TOTP code. Each of the 10 codes works exactly once (case and spaces don't
matter). Once you're in, the account menu does the rest, with no host-side reset:
**Two-step verification** links a new authenticator app after your password and a recovery code
in place of the old app's code, and **Recovery codes** shows how many codes are left and makes a
new set (after your password and a code from the new app).

## Have a passkey

A registered passkey (Settings → Security → App lock) is a complete, independent sign-in
method: "Sign in with passkey" on the login screen needs neither the password nor a TOTP code,
and it even works while the account is 423-locked. If you registered one, this is the fastest
way back in. (It does not clear the failed-attempt counter, though: wrong attempts counted before
it still count until a successful password sign-in, or until a lock they caused has run out.)

The one state where it will not help is a half-finished 2FA setup: passkey sign-in is refused
until enrollment is complete, so after a host-side reset you must finish the wizard.

## Lost the authenticator *and* the recovery codes — or the password

On Balance Cloud, **Forgot your password?** on the sign-in page starts this for you: the hosting
side mails a one-time link that sets a new password (and, after its own checks, can reset 2FA too).
A self-hosted installation has no mail path, so the rest of this section is the way.

This needs shell access to the host (SSH or console) — which is the trust anchor of a
self-hosted app: whoever controls the box controls the instance.

```bash
sudo systemctl stop balance.service
cd /opt/balance/backend
sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.reset_2fa
sudo systemctl start balance.service
```

(Add `--yes` to skip the confirmation prompt, e.g. over a non-interactive SSH session. Run it
as the `balance` user as shown — running it as root can leave root-owned database files that
break the service.)

Lost the password as well? Add `--new-password`
(`sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.reset_2fa --new-password`): the script asks for a
new one twice (12 to 256 characters, and none the app itself refuses: a common or leaked password,
or your username or "balance" give or take capitals, digits and punctuation) and stores it with
the reset. The wizard only accepts the
account's current password, so this is the moment to set a new one — not later, in the browser.

> **Check which database you are pointing at first.** `reset_2fa` acts on the database
> `DATABASE_URL` names. `sudo` does not hand your shell's environment on, so a
> `DATABASE_URL` exported there — from a restore drill, a copy of the database, a second
> instance — does not reach the script: it takes the `DATABASE_URL` line in `backend/.env`
> (`backend/data/balance.db` when there is none). There is no undo; the recovery codes and
> passkeys are gone.
>
> ```bash
> sudo grep '^DATABASE_URL=' /opt/balance/backend/.env
> ```
>
> No output means `backend/data/balance.db`. If it prints a path, make sure it is the instance
> you intend to unlock before running anything above.

This clears TOTP, deletes all recovery codes, revokes every passkey and active session,
switches every named API key off and ends an "Account locked" lock, dropping the instance back to
the first-run setup wizard, which takes the right password at once. It prints how many of each it
revoked.
The reset treats itself as a lockout / suspected-compromise action, so it deliberately leaves no
sign-in method standing except the password:

- **Passkeys are deleted.** A passkey is a full passwordless sign-in, so leaving them would mean
  a lost or stolen passkey still logs in after the "reset". Re-enroll from Settings once you are
  back in. (The App lock screen's **Disable** button is *not* an equivalent — it only turns the
  lock off in the current browser and deletes nothing server-side.)
- **Sessions are revoked.** Every signed-in device is logged out; open dashboard tabs error until
  the wizard is completed.
- **API keys are switched off.** A named key lets a script in without the password or a code, so
  it would outlast the reset too. The keys stay under Settings → API keys, marked *Revoked*;
  delete them and make new ones for the scripts you still use.
- **A passkey cannot be used to get back in during the reset window.** Passkey sign-in is refused
  with a 403 until 2FA enrollment is complete, so finishing the wizard is the only way forward.

What it does **not** touch:

- **Your password** — unless you add `--new-password`. The wizard's first step asks for it and
  takes no other: a wizard that took whatever password its visitor typed handed the account to
  whoever reached it before you did. If the password is what you lost, the `--new-password`
  reset above is therefore also the password-reset procedure. Your data is untouched either way.
  Wrong passwords in the wizard count towards the same lock as wrong sign-ins, and per address
  the same way: one address puts no more than three of them on the account and is then refused
  for 15 minutes, so a stranger who knows your username cannot keep you out of the wizard
  ("Account locked" above). Finishing the wizard starts the count again. A new username that your
  password spells, give or take capitals, digits and punctuation, is refused there with a sentence
  that asks for another username: the password is the one the wizard wants, so type another name,
  not another password.

> **Finish the wizard immediately.** From the reset until the wizard completes, the setup
> endpoints are open to anyone who can reach the dashboard port. They ask for the account's
> password and brake guessing as the sign-in does, but whoever knows the password can enrol an
> authenticator of their own there. Same rule as at install time
> (see [first-run.md](first-run.md)).

You'll get a fresh QR to scan and 10 new recovery codes. Store them better this time — paper
is fine.

## A wrong `TRUSTED_PROXY_IPS` — passkeys refused, everyone rate-limited together

The list of proxies believed about the visitor is editable in Settings → System → *Reverse proxy*
and in `backend/.env`. The two loopback entries cannot be removed there, and the screen refuses a
range of every address or one containing your own — but a value edited by hand can still be wrong,
and the symptoms are these: passkeys refused at sign-in with a message naming `WEBAUTHN_RP_ID`
(the RP ID is being derived from the wrong host), the session cookie set without `Secure` behind
TLS, and — if loopback was dropped — every visitor sharing one login rate-limit bucket, so ten
failed attempts by anyone lock everyone out for a minute.

Password + TOTP keep working throughout, so the screen is usually reachable: put the list right
there. If it is not, on the box:

```bash
sudo setsid -w runuser -u balance -- nano /opt/balance/backend/.env      # TRUSTED_PROXY_IPS=127.0.0.1,::1,<your proxy's IP>
sudo systemctl restart balance.service balance-frontend.service
```

Keep `127.0.0.1,::1` in it whatever else you add. The frontend's journal names the peer it
replaced a header from (`journalctl -u balance-frontend.service`), which is the address that
belongs on the list.

## Changed or lost `SECRET_KEY`

Sessions survive a key change, but the TOTP secret is encrypted with a key derived from
`SECRET_KEY` — with the wrong key, 2FA verification fails with a server error (the log points
you at the fix). Two distinct cases:

- **Rotating deliberately:** run
  `cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.rotate_secret`
  (it asks for confirmation; `--yes` skips that). It generates a new key and re-encrypts the
  at-rest secrets in the database, so 2FA and notifications keep working. One thing does break:
  encrypted backups taken under the old key can no longer be restored — take a fresh backup
  right after rotating. (The `--auto` flag you may see elsewhere is different: it only heals a
  placeholder key and is a no-op on a healthy one.)
- **Key is gone** (restored a database without its matching `.env`): run the 2FA reset above,
  which re-enrolls TOTP under the current key.

[backup-and-recovery.md](backup-and-recovery.md) covers why the `.env` belongs in your backups.

## If you suspect someone else got in

The 2FA reset alone revokes nothing — do these, in order:

1. Change the password (user menu → Change password). This immediately revokes every session
   except the one you're using, and switches every named API key off.
2. Remove passkeys you don't recognise or don't need (see the passkey note above — the
   reset-and-re-enroll flow, not the Disable button).
3. Run the 2FA reset above to get a new TOTP secret and fresh recovery codes.
4. If you had cloud copilot providers or machine API keys configured, rotate those secrets
   with their providers.

## Further reading

- [first-run.md](first-run.md) — the wizard you'll land in after a reset
- [backup-and-recovery.md](backup-and-recovery.md) — `SECRET_KEY`, backups and restores
- [enable-banking.md](enable-banking.md) — bank connections are unaffected by any of the above
