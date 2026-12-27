/**
 * The one translator both i18n scripts use, and where its key comes from.
 *
 * DEEPL IS GONE (owner, 8 September 2026: "deepl mag er helemaal uit want die werkt niet meer").
 * It was the preferred engine for a year and its quota ran out; every path that reached for it
 * first now reaches for an LLM instead. Two things improve by the removal rather than merely
 * surviving it: the provider chain — try one, fall back to the other, report which — is gone, and
 * with it the class of defect DeepL kept producing on placeholders (`{pages}` came back as the
 * word "website", and 124 strings across twenty languages had a placeholder glued to its
 * neighbour).
 *
 * WHERE THE KEY COMES FROM, and this reverses a decision recorded in this repo. The script used to
 * say the app's assistant credentials were "deliberately NOT used here — translating with the
 * production assistant credentials is not wanted". The owner has since ruled the other way, twice:
 * the key in the config IS the translation key. So `backend/.env` is the fallback, and an explicit
 * `LLM_TRANSLATE_*` still wins for a one-off run against another provider.
 *
 * THE KEY IS NEVER PRINTED. Not in the "translating via X" line, not in an error, not in a retry
 * warning. The provider name is what a reader needs; the key is what a log must never hold.
 */

import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const BACKEND_ENV = join(HERE, "..", "..", "..", "backend", ".env");

/** What to call a language when asking a model for it. Shared, so both scripts ask alike. */
export const LANGUAGE_NAMES = {
  nl: "Dutch",
  de: "German",
  fr: "French",
  es: "Spanish",
  pt: "European Portuguese",
  it: "Italian",
  fi: "Finnish",
  sv: "Swedish",
  nb: "Norwegian Bokmål",
  da: "Danish",
  pl: "Polish",
  cs: "Czech",
  sk: "Slovak",
  sl: "Slovenian",
  et: "Estonian",
  lv: "Latvian",
  lt: "Lithuanian",
  el: "Greek",
  hu: "Hungarian",
  ro: "Romanian",
  bg: "Bulgarian",
  hr: "Croatian",
  is: "Icelandic",
};

/** Haiku is enough for a UI string and is what the app already reaches for. Not exported: both
 *  scripts get their model through `loadLlmConfig`, so a second reader would be a second answer. */
const LLM_DEFAULT_MODELS = {
  anthropic: "claude-haiku-4-5-20251001",
  openai: "gpt-4o-mini",
  gemini: "gemini-flash-latest",
};

/**
 * Each key's value in a `backend/.env` text, the last line winning, a `# comment` read as
 * python-dotenv 1.2.4 reads it, as the shell readers do since #2365: a blank and then `#` right
 * after the `=` is an empty value; an unquoted value ends at a blank followed by `#`; a quoted one
 * at its closing quote. `KEY=#text`, with no blank, keeps the text.
 *
 * @param {string} text
 * @returns {Map<string, string>}
 */
export function envValuesFromText(text) {
  const values = new Map();
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*([A-Z0-9_]+)\s*=([^\S\n]*)(.*)$/.exec(line);
    if (!m) continue;
    const raw = m[3].trim();
    // One layer of quotes, which is what an operator's editor tends to add.
    const quoted = /^(["'])(.*?)\1(?:\s*#.*)?$/.exec(raw);
    if (m[2] && raw.startsWith("#")) values.set(m[1], "");
    else values.set(m[1], quoted ? quoted[2] : raw.replace(/\s+#.*$/, "").trimEnd());
  }
  return values;
}

/**
 * The app's own assistant key, by provider, read straight from `backend/.env`.
 *
 * Deliberately a flat line scan rather than a dotenv library: this is a build script, the file is
 * `KEY=value` by construction, and a dependency added for six lines is a dependency the whole
 * frontend then carries.
 */
function keyFromBackendEnv() {
  if (!existsSync(BACKEND_ENV)) return null;
  const values = envValuesFromText(readFileSync(BACKEND_ENV, "utf8"));
  // Anthropic first: it is the app's own stance (no Gemini; Anthropic or OpenAI), and it is the
  // provider the assistant is configured against on this box.
  for (const [provider, name] of [
    ["anthropic", "ASSISTANT_API_KEY_ANTHROPIC"],
    ["openai", "ASSISTANT_API_KEY_OPENAI"],
  ]) {
    const key = values.get(name);
    if (key) return { provider, apiKey: key, source: name };
  }
  return null;
}

/**
 * Resolve the translator, or null when there is none.
 *
 * `LLM_TRANSLATE_PROVIDER` + `LLM_TRANSLATE_API_KEY` win, for a one-off run against a provider the
 * app is not configured for. Otherwise the app's own key is used. `source` says which, so the
 * script can tell a reader where it got its translator WITHOUT telling them the key.
 */
export function loadLlmConfig() {
  const provider = (process.env.LLM_TRANSLATE_PROVIDER || "").trim().toLowerCase();
  const apiKey = (process.env.LLM_TRANSLATE_API_KEY || "").trim();
  const model = (process.env.LLM_TRANSLATE_MODEL || "").trim();
  if (provider && apiKey) {
    return { provider, apiKey, model: model || LLM_DEFAULT_MODELS[provider] || "", source: "env" };
  }
  const fromConfig = keyFromBackendEnv();
  if (!fromConfig) return null;
  return {
    ...fromConfig,
    model: model || LLM_DEFAULT_MODELS[fromConfig.provider] || "",
  };
}

/** One line a script may print about its translator. Never contains the key. */
export function describeTranslator(cfg) {
  return cfg.source === "env"
    ? `${cfg.provider} (${cfg.model}), from LLM_TRANSLATE_*`
    : `${cfg.provider} (${cfg.model}), key from backend/.env ${cfg.source}`;
}

/**
 * Pull the JSON object out of a chat reply.
 *
 * Stripping a leading fence is not enough: a model that prefixes one sentence ("Here are the
 * translations:") produced a hard failure after two retries, which reads as "the translator is
 * broken" rather than "the wrapper moved". So take the outermost braces and let JSON.parse
 * decide — anything outside them was never ours.
 */
export function stripCodeFence(text) {
  const t = text
    .replace(/^\s*```(?:json)?\s*/i, "")
    .replace(/\s*```\s*$/i, "")
    .trim();
  if (t.startsWith("{")) return t;
  const first = t.indexOf("{");
  const last = t.lastIndexOf("}");
  return first >= 0 && last > first ? t.slice(first, last + 1) : t;
}

/**
 * True when a batch reply holds exactly the numeric keys "0" … `count - 1`, each a string.
 *
 * A reply that drops one string shifts every later translation onto the next key, and the last
 * key would fall back to English without a word (#1928, 4 October 2026: German showed the
 * yearly-spend sentence under a SimpleFIN hint). Such a reply is a failed attempt.
 */
export function sameNumericKeys(parsed, count) {
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return false;
  const keys = Object.keys(parsed);
  if (keys.length !== count) return false;
  for (let j = 0; j < count; j++) {
    if (typeof parsed[String(j)] !== "string") return false;
  }
  return true;
}

/** Ask the model for JSON and hand back its raw text. The caller parses and validates. */
export async function llmChatJson(cfg, system, user) {
  const { provider, apiKey, model } = cfg;
  if (provider === "gemini") {
    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          system_instruction: { parts: [{ text: system }] },
          contents: [{ role: "user", parts: [{ text: user }] }],
          generationConfig: { temperature: 0, responseMimeType: "application/json" },
        }),
      },
    );
    if (!res.ok) throw new Error(`Gemini HTTP ${res.status} ${await res.text()}`);
    return (await res.json()).candidates[0].content.parts[0].text;
  }
  if (provider === "openai") {
    const res = await fetch("https://api.openai.com/v1/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify({
        model,
        temperature: 0,
        response_format: { type: "json_object" },
        messages: [
          { role: "system", content: system },
          { role: "user", content: user },
        ],
      }),
    });
    if (!res.ok) throw new Error(`OpenAI HTTP ${res.status} ${await res.text()}`);
    return (await res.json()).choices[0].message.content;
  }
  if (provider === "anthropic") {
    const res = await fetch("https://api.anthropic.com/v1/messages", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-api-key": apiKey,
        "anthropic-version": "2023-06-01",
      },
      body: JSON.stringify({
        // 4096 truncated a full batch of long sentences mid-object, and a truncated reply is
        // indistinguishable from a malformed one at the parse site — it retried twice and then
        // reported "non-JSON", which sends you looking at the wrapper instead of the length.
        model,
        max_tokens: 16384,
        system,
        messages: [{ role: "user", content: user }],
      }),
    });
    if (!res.ok) throw new Error(`Anthropic HTTP ${res.status} ${await res.text()}`);
    const payload = await res.json();
    if (payload.stop_reason === "max_tokens") {
      throw new Error(
        `Anthropic hit max_tokens — raise it or lower the batch (${user.length} chars sent)`,
      );
    }
    // The FIRST TEXT BLOCK, not the first block. A reasoning model answers with a `thinking`
    // block ahead of its reply, so `content[0].text` was `undefined` — which reaches the parse
    // site as "non-JSON" and sends you looking at the prompt instead of at this line.
    return (payload.content.find((block) => block.type === "text") || {}).text || "";
  }
  throw new Error(`Unsupported LLM provider: ${provider}`);
}
