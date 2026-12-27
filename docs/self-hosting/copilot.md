# The AI copilot

Balance ships with an assistant that works **fully local, out of the box** — no account, no API
key, no cloud. Connecting an LLM provider is optional and adds free-text understanding and an
agentic chat; this page covers what each mode can do, exactly what leaves your machine when,
and the guardrails around cost and abuse.

## What works with no setup at all

The always-on engine is a deterministic, local structured-query engine: it recognises about 40
kinds of question ("what did I spend on groceries last month?", "how much can I safely
spend?") and answers them as local database aggregations. Nothing is sent anywhere. Two limits to know: it
understands **English only**, and free-form questions outside its patterns get a "didn't
understand" rather than an answer.

The copilot lives on the dashboard as the floating orb (desktop/tablet only — the phone shell
has no assistant surface). The orb is always there: it is not a dashboard card and has no line in
the dashboard's customize panel. The weekly digest also works without a provider, with
deterministically generated text.

## Adding an LLM

Configure under **Settings → Assistant** (on demo instances this section is locked). Three
providers:

| Provider | Needs | Where it runs |
|---|---|---|
| `anthropic` | An Anthropic API key | Cloud |
| `openai` | An OpenAI API key | Cloud |
| `ollama` | An [Ollama](https://ollama.com) server (`ASSISTANT_OLLAMA_URL`, default `http://localhost:11434`, this machine) **and** a pulled model name in `ASSISTANT_MODEL` | **Where `ASSISTANT_OLLAMA_URL` points** — this machine by default, and then nothing leaves the box (see the privacy note below) |

Model selection for the cloud providers: leave the model empty for a sensible default, pick
one of the stable tier keywords `fast` / `balanced` / `powerful`, or paste a raw model id.
(The tier keywords are cloud-only — for Ollama the field is always the literal model name.)
**Ollama has no default model** — with the model field empty the LLM engine silently stays off
and the copilot keeps answering locally, with no error shown.

Provider choice, model, Ollama URL and the transaction-sharing toggle are stored in the app
(database); API keys are written to `backend/.env`, one per provider (`ASSISTANT_API_KEY_ANTHROPIC`,
`ASSISTANT_API_KEY_OPENAI`), and the status and the model list read the key of the provider they
are about. An older single `ASSISTANT_API_KEY` still counts, but only for the provider in
`ASSISTANT_PROVIDER`. Changes apply without a service restart.
The Ollama URL is checked when it is saved, and again before every request to it — so a URL
written to `.env` by hand is checked too: an address with a query (`?`) or fragment (`#`), one in
169.254.0.0/16 (or fe80::/10), or one of this app's own ports on this machine (8000, 3000, the
demo's 8100, 8101 and 3001, the landing's 3100 — by `localhost` or by the machine's LAN address) is
refused, also when a host name resolves to one. A refused URL is not contacted; **Save**, **Load
available models** and **Test connection** show the reason. Ollama on this machine
(`http://localhost:11434`) or on another machine on your network is fine.
The five guardrail variables below are `.env`-only — see
[configuration.md](configuration.md).

## What leaves the box — precisely

With **no provider**: nothing, ever. With **Ollama**: nothing leaves the box as long as
`ASSISTANT_OLLAMA_URL` points at this machine (it is just a URL — point it at another host and
that host receives everything below). With a **cloud provider**:

- **Single questions** (`/ask`): only the question text plus a fixed intent schema — and only
  when the local parser failed to understand the question first. No financial data is included;
  the returned intent is executed locally.
- **Chat**: each turn sends the conversation text, your category and account **names**, any
  facts you asked the copilot to remember, and a grounding brief that includes **computed
  aggregate amounts** — month-to-date income/spending/net, a typical-month baseline, net worth
  and available buffer, your biggest category this month with its amount, active alert labels
  and top insight lines. Results of the copilot's read tools (aggregates it computes to answer
  you) are also part of the conversation. Individual transaction rows are **not** included —
  unless the next toggle is on.
- **"Let the assistant read individual transactions"** (`ASSISTANT_SHARE_TRANSACTIONS`,
  **off by default**): while off (the default), individual rows never leave the box — the
  copilot answers from the aggregates above. Turn it on and the chat gains a row-level tool
  that reads up to 20 transactions per call — each row is date, amount,
  counterparty/description and a category id — and sends them to the provider as tool
  results. Turning it on is the deliberate opt-in for row-level detail answers. (An install
  that had already set this from the dashboard keeps its stored choice; the off default only
  applies to fresh installs and ones that never touched the setting.)
- **The weekly digest** also uses the provider when one is configured: its aggregate facts
  (period income/spending/net, top categories with amounts, new recurring merchants, alert
  count) are sent to the LLM to write the summary prose — without you asking anything. Digest
  calls are deliberately **not** charged to the interactive daily cap (a passive background
  call should never eat the budget you type into); they have their own
  `ASSISTANT_DIGEST_DAILY_CALL_CAP` instead, and the result is cached per period.
- **"Insights with AI"** (`ASSISTANT_INSIGHTS`, **off by default**), the switch under the
  transactions toggle in Settings → Assistant once a provider is chosen: it puts "Why?" under each
  finding on the Insights page, as long as a provider is set. Asking why a finding stood out sends
  that one finding, recomputed on the
  server: the category's name, this month's amount, your normal, the difference and the
  percentage (or the streak, or the share of your income you kept, with the month's income and
  spending), and a recognised trip as a country, a number of days and a number of payments. With
  the transactions toggle on it also sends the month's three largest shops in that category (name,
  number of payments, total) and its largest payment (shop, amount, date). The answer is cached,
  and a cloud call spends `ASSISTANT_DIGEST_DAILY_CALL_CAP`.

Chat writes are confirm-first: the copilot can only *propose* actions (set a budget, savings
goal or savings target date, rename a category, create a categorisation rule, set a
low-balance threshold, remember a fact) and nothing executes until you confirm it in the UI.

## Guardrails

| Variable | Default | What it does |
|---|---|---|
| `ASSISTANT_RATE_LIMIT_PER_MINUTE` | 60 | Per-network sliding-window limit on ask/chat (a network is an IPv4 address or an IPv6 /48) (HTTP 429 beyond it). A runaway-script ceiling, not a UX limit. |
| `ASSISTANT_DAILY_CALL_CAP` | 200 | Global daily budget, reset at midnight in the installation's time zone, counted only while a cloud provider is configured — note it counts every ask/chat request, including ones the local engine ends up answering. Ollama is exempt. |
| `ASSISTANT_DIGEST_DAILY_CALL_CAP` | 24 | Separate daily budget for the proactive digest's cloud call, so passive polling can't eat the interactive cap above. When it is spent the digest still arrives — written by the deterministic summary instead of the AI. The Insights page's *Why?* spends the same budget and, once it is spent, has no answer until midnight. Ollama is exempt. |
| `ASSISTANT_AGENT_BUDGET_SECONDS` | 30 | Wall-clock budget for one agentic loop; on exhaustion the copilot answers from what it gathered, or falls back to a local answer. |
| `ASSISTANT_HISTORY_RETENTION_DAYS` | 180 | Conversations idle longer than this are pruned weekly. `0` keeps forever. |

All three counters are in-memory: a backend restart resets them.

**Prompt caching (Anthropic only).** One question runs up to eight steps of the copilot's
read/act loop, each sending the same instructions. Those steps ask Anthropic to cache that shared
start for five minutes: the first step pays 1.25× the input price for it, every later step 0.1×,
and answers sooner. The streamed final answer has instructions of its own and asks for no cache,
since nothing would read it. Anthropic caches only from a model's minimum length (4,096 tokens for
the default Haiku model, 1,024 for the `balanced` and `powerful` tiers); below it nothing is cached
and nothing extra is paid. The backend log shows per call, at INFO, the tokens the cache wrote and
read (counts only). Caching changes price and speed, not what is sent. OpenAI caches by itself;
Ollama is unchanged.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Copilot answers feel local / basic despite Ollama being configured | `ASSISTANT_MODEL` is empty — Ollama needs an explicit pulled model name. |
| A reply mid-conversation switches to the structured local answer card ("Computed from N transactions …") | The agent ran out of steps or time before it had an answer from what it gathered, or the model twice sent a reply that could not be read — it falls back to the local engine rather than failing. |
| A reply reads "I couldn't reach …" with an error in brackets | The provider call failed (a network error, a wrong key, a provider that is down) — no local answer replaces it. Check the key and model (for Ollama the server URL and the pulled model) under Settings → Assistant and press **Test connection**. |
| HTTP 429 on chat | Two possible causes, distinguished by the message: "Too many requests" is the per-minute rate limit (wait a minute); "Daily assistant limit reached" is `ASSISTANT_DAILY_CALL_CAP` (resets at midnight). |
| Streaming replies arrive as one lump behind a reverse proxy | Proxy buffering — see [expose.md](expose.md). |
| Settings → Assistant is greyed out | Demo instance — assistant configuration is locked there. |

## Further reading

- [configuration.md](configuration.md) — every `ASSISTANT_*` variable with defaults
- [expose.md](expose.md) — streaming behind a reverse proxy
- [../rules/copilot.md](../rules/copilot.md) — contributor-facing internals (engines, intents,
  the eval gate)
