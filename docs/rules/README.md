# The Balance rule set

Per-area conventions, pitfalls and gotchas. The task router is the "Where the details live"
table in [CLAUDE.md](../../CLAUDE.md) — read the matching file **before** touching an area; this
page is the human-facing inventory of what lives where.

| File | Covers |
|---|---|
| [backend-architecture.md](backend-architecture.md) | Repository layout, version derivation, DB/sessions, sync flow, net worth, money aggregation, balance precedence, internal-transfer matcher, categorisation, demo mode, Alembic migration conventions. |
| [dashboard-and-features.md](dashboard-and-features.md) | Dashboard aggregates, envelope budgeting, alerts, notifications, forecast, FX/investments, subscriptions, reconciliation, PWA. |
| [copilot.md](copilot.md) | The AI copilot's two engines (deterministic local intent parser + agentic cloud tool loop), insights, LLM providers, privacy gate, eval gate. |
| [frontend.md](frontend.md) | React Query invalidation, theme system (Linnen light / Cognac Noir dark), branding + BrandMark, DateInput, mobile app shell, 22-locale i18n workflow. |
| [design-system.md](design-system.md) | The audited design decisions behind ADR-0017: measured token values, contrast and colour-vision numbers, the amount-sign rule, and what was deferred with the trigger to revisit. |
| [palette-brief.md](palette-brief.md) | What a new light or dark colour scheme has to satisfy — every role that needs a value, the contrast and colour-vision floors, printing — measured by `frontend/scripts/check-palette.mjs`. |
| [import-and-reports.md](import-and-reports.md) | Bank-statement import (one-step + preflight/commit paths, bank-specific parsers), reports, drag-and-drop report builder, headless PDF renderer. |
| [security.md](security.md) | Production strict mode, loopback-only backend + `EXPOSE_HOST`, systemd sandboxing, login/sessions/2FA/WebAuthn, security headers, public waitlist & founding data (GDPR), `SECRET_KEY` rotation & 2FA recovery. |
| [enable-banking.md](enable-banking.md) | Enable Banking (PSD2 AIS) integration — JWT RS256 auth, AIS endpoints, authorisation/session flow gotchas; the full API reference is [../enable-banking-api.md](../enable-banking-api.md). |
| [config-and-conventions.md](config-and-conventions.md) | The release-preflight quality gate, common commands, test suites, env-var table, implementation conventions, branch/commit style. |
| [working-practice.md](working-practice.md) | How a claim about this repo is made safe: measuring, assertions that cannot fail, working on a shared tree, acceptance sentences. |
| [deferred-issues.md](deferred-issues.md) | Consciously deferred or declined decisions with rationale — money-as-Float (ADR-0003, superseded by ADR-0045 module by module until #1852), waitlist email encryption, `SECRET_KEY_PREVIOUS`, owner-signed audit deferrals. |
| [retired-i18n/](retired-i18n/) | UI strings taken off the screen, kept in English and Dutch with the date and the reason, so they can come back without being translated again. |
