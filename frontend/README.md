# Balance — Frontend

The Next.js 15 dashboard (App Router), served by `server.mjs` as `balance-frontend.service`
on port 3000, proxying `/api/*` to the loopback backend.

- Run it: see the root [README](../README.md) for the installed setup, or `npm run dev` for
  development (backend on `127.0.0.1:8000` expected).
- Checks: `npm run lint && npm run format:check && npm run type-check && npm run test && npm run i18n:check`
- Conventions, theme, i18n workflow: [docs/rules/frontend.md](../docs/rules/frontend.md)
- Contributing: [CONTRIBUTING.md](../CONTRIBUTING.md)
