/**
 * When the frontend starts warning that a bank consent is running out.
 *
 * ONE NUMBER, IN ONE PLACE. It used to live in `bank-connections.tsx` as the frontend's single
 * statement of it, which was true until a second screen wrote the same fact as a bare literal:
 * the accounts panel compared against 30 and started warning five days later than the settings
 * screen and the backend, for the same consent (#473). Neither screen was wrong on its own, and
 * nothing read both — the same shape as the `< 14` against `<= 14` gap that made
 * `scripts/check_consent_threshold.py` necessary in the first place.
 *
 * Must equal `_CONSENT_WARNING_DAYS` in `backend/app/services/sync_extractors.py`. That check
 * reads this file and that one, so the number cannot drift between the two languages without a
 * gate saying so.
 *
 * WHY 35 and not 14: renewing a PSD2 consent means logging in at your bank and walking a sequence
 * of screens, not clicking a button. Two weeks is short if someone is away or misses the message,
 * and when a consent lapses the sync stops and every figure in the app quietly stops being
 * current. The warning is cheap; missing it is not.
 */
export const CONSENT_WARNING_DAYS = 35;
