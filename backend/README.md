# Balance — Backend

FastAPI backend for Balance. Use the root installer for the supported production setup:

```bash
git clone https://github.com/meetbalance-app/balance
cd balance
bash install.sh
```

After installation, open the dashboard and follow the first-run wizard to create your admin account, set up 2FA, and connect Enable Banking later if needed.

## Quality gates

```bash
uv run ruff check . && uv run mypy app && uv run pytest -q
```

Contributor guide: [CONTRIBUTING.md](../CONTRIBUTING.md) · Architecture:
[docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
