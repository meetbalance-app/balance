#!/usr/bin/env bash
# Every secret shape this project handles is caught before it can be committed — and nothing else is.
#
# WHY THIS EXISTS. The four locks between a secret and two public remotes are `.gitignore`, the
# pre-commit hook, the preflight's full-history scan and CI's. All four are only as good as the
# ruleset, and on 2026-08-22 the ruleset missed the one key shape actually present on the box: an
# Anthropic API key. OpenAI's `sk-…` was caught by `generic-api-key`, Anthropic's `sk-ant-…` was
# not, with the same variable name and the same entropy (issue #512). Nothing measured that,
# because "gitleaks is wired in" is a statement about wiring, not about coverage.
#
# IT ASSERTS BOTH DIRECTIONS. A rule that fires on everything is as broken as one that fires on
# nothing, and it is the direction nobody tests: the negatives below include the six-character
# `sk-ant` literal that `backend/tests/test_assistant.py` monkeypatches in, prose naming the
# prefix, and a file holding no secret at all. If a future rule is loosened to `sk-ant-`, this
# script goes red on the negatives rather than quietly failing every build that mentions Anthropic.
#
# NO SECRET-SHAPED LITERAL LIVES IN THIS FILE, and none of the values is valid at any provider.
# They are generated at run time, so the script cannot itself become a finding in the full-history
# scan it exists to protect — a hardcoded 48-character high-entropy string beside the word `key` is
# exactly what `generic-api-key` is for.
#
# FROM A FIXED SEED, NOT FROM `/dev/urandom`, and that is a correction rather than a convenience.
# The first version drew fresh randomness each run and went red once in roughly forty runs on the
# OpenAI row: `generic-api-key` drops a finding whose value contains one of gitleaks' stopwords, and
# a random 48-character string sometimes spells one. A gate that fails 2% of the time for no reason
# teaches everybody to re-run it. Seeded means the same eight values every run on every machine, so
# a red row is always a change in the ruleset and never a draw.
#
# IT NEVER TOUCHES THE REAL INDEX. Staging happens against a throwaway `GIT_INDEX_FILE` copied
# from the real one, so a run in the middle of a half-staged commit cannot disturb it; the probe
# file is removed on every exit path, and the script fails if the porcelain status changed.
set -uo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
# THE PROBE LIVES IN AN IGNORED DIRECTORY, and that is not tidiness. The first version wrote it to
# `frontend/src/lib/` — a real source path, to prove the scanner sees real source. All 65 preflight
# stages run CONCURRENTLY, so for the ~1s this script holds that file, two unrelated stages walked
# `frontend/src/**`, found it, and one of them died on it after it vanished mid-walk. A check that
# breaks its neighbours is not a check. `.cache/` is gitignored, so no tree-walking gate enumerates
# it; `git add -f` stages it anyway, which is all gitleaks needs.
PROBE=".cache/secret-shape-probe.txt"
TMP="$(mktemp -d)"
BEFORE="$(git status --porcelain)"

cleanup() {
  rm -f "$ROOT/$PROBE"
  rm -rf "$TMP"
  local after; after="$(git status --porcelain)"
  if [[ "$after" != "$BEFORE" ]]; then
    echo "FAIL: this script changed the working tree. Before/after differ:" >&2
    diff <(printf '%s\n' "$BEFORE") <(printf '%s\n' "$after") >&2 || true
    exit 2
  fi
}
trap cleanup EXIT

# WITHOUT THE BINARY THIS MEASURES NOTHING, AND SAYS SO (#1592). It printed SKIP and exited 0, which
# every job reads as green: a check that passed without looking. 66 is the preflight's NOT RUN
# status (scripts/lib/stage_runner.sh), listed there as not measured, and any workflow reads it as
# the failure it is.
if ! command -v gitleaks >/dev/null 2>&1; then
  echo "NOT RUN — gitleaks is not installed; the pre-commit hook and CI both scan, and this check needs the binary to measure the ruleset."
  exit 66
fi

# Deterministic per (alphabet, length, label) — see the seed note above.
rand() { # $1 = alphabet class  $2 = length  $3 = seed label
  python3 -c '
import random, string, sys
alphabets = {"key": string.ascii_letters + string.digits + "-_",
             "alnum": string.ascii_letters + string.digits,
             "b32": string.ascii_uppercase + "234567",
             "b64": string.ascii_letters + string.digits + "+/"}
rng = random.Random(sys.argv[3])
print("".join(rng.choice(alphabets[sys.argv[1]]) for _ in range(int(sys.argv[2]))))
' "$1" "$2" "$3"
}

# One probe: write the payload, stage it against the throwaway index, scan exactly as the
# pre-commit hook scans, and report whether gitleaks found anything. Reads the EXIT CODE, never the
# log line — gitleaks' own "no leaks found" contains the substring "leaks found", so a grep for it
# calls every clean scan a leak.
#
# WITH A PATH, THE BODY IS STAGED THERE AND WRITTEN NOWHERE (#1617). An allowlist entry is decided
# by the path gitleaks is shown, so a probe in `.cache/` says nothing about a directory the ruleset
# treats differently — and `backend/tests/` was exempt as a whole. The blob goes straight into the
# throwaway index under that path, so no file appears where the concurrent stages walk.
scan() { # $1 = file body  [$2 = path to stage it at] → echoes "found" or "clean"
  cp "$ROOT/.git/index" "$TMP/index"
  if [[ -n "${2:-}" ]]; then
    local blob; blob="$(printf '%s\n' "$1" | git hash-object -w --stdin)"
    GIT_INDEX_FILE="$TMP/index" git update-index --add --cacheinfo "100644,$blob,$2" >/dev/null 2>&1
  else
    mkdir -p "$(dirname "$ROOT/$PROBE")"
    printf '%s\n' "$1" > "$ROOT/$PROBE"
    GIT_INDEX_FILE="$TMP/index" git add -f "$PROBE" >/dev/null 2>&1
  fi
  local rc=0
  GIT_INDEX_FILE="$TMP/index" gitleaks protect --staged --redact --no-banner \
    -c "$ROOT/.gitleaks.toml" >/dev/null 2>&1 || rc=$?
  rm -f "$ROOT/$PROBE"
  [[ $rc -eq 0 ]] && echo clean || echo found
}

fails=0
expect() { # $1 = found|clean  $2 = label  $3 = body  [$4 = path to stage it at]
  local got; got="$(scan "$3" "${4:-}")"
  if [[ "$got" == "$1" ]]; then
    printf '  ok    %-46s %s\n' "$2" "$got"
  else
    printf '  FAIL  %-46s expected %s, got %s\n' "$2" "$1" "$got"
    fails=$((fails + 1))
  fi
}

echo "Secret shapes this project handles — staged one at a time, scanned as the commit hook scans:"

# --- must be CAUGHT -----------------------------------------------------------------------------
expect found "Anthropic API key (sk-ant-api03-...)" \
  "const key = \"sk-ant-api03-$(rand key 95 anthropic)\";"
expect found "OpenAI API key (sk-...)" \
  "const key = \"sk-$(rand alnum 48 openai)\";"
# The newer OpenAI shapes (#1734), url-safe, with the segment real keys carry in the middle.
expect found "OpenAI project key (sk-proj-...)" \
  "const key = \"sk-proj-$(rand key 74 openai-project-a)T3BlbkFJ$(rand key 74 openai-project-b)\";"
expect found "OpenAI service-account key (sk-svcacct-...)" \
  "const key = \"sk-svcacct-$(rand key 74 openai-svcacct-a)T3BlbkFJ$(rand key 74 openai-svcacct-b)\";"
expect found "GitHub personal access token (ghp_...)" \
  "const token = \"ghp_$(rand alnum 36 github)\";"
# Base32, the alphabet a real key id is written in (#1617). The probe drew from A-Z and 0-9, and
# gitleaks 8.30, the version CI installs and pre-commit pins, reports no AKIA value holding 0, 1, 8
# or 9: this row was clean there, and passed only under the 8.16 a Debian box runs.
expect found "AWS access key id (AKIA...)" \
  "const id = \"AKIA$(rand b32 16 aws)\";"
expect found "PEM private key" \
  "$(printf -- '-----BEGIN PRIVATE KEY-----\n%s\n-----END PRIVATE KEY-----' "$(rand b64 200 pem)")"

# --- CAUGHT in the test tree too (#1617) --------------------------------------------------------
# `backend/tests/` was allowlisted by path, so any value passed there; its fixtures are allowlisted
# by value now. Two of the shapes above, staged at a test path (see `scan`).
expect found "PEM private key under backend/tests/" \
  "$(printf -- '-----BEGIN PRIVATE KEY-----\n%s\n-----END PRIVATE KEY-----' "$(rand b64 200 pem)")" \
  "backend/tests/test_secret_shape_probe.py"
expect found "Anthropic API key under backend/tests/" \
  "KEY = \"sk-ant-api03-$(rand key 95 anthropic)\"" \
  "backend/tests/test_secret_shape_probe.py"

# --- must be LEFT ALONE -------------------------------------------------------------------------
# The control the rest of the file is worthless without: an ordinary source file must come back
# clean. Every "found" above says nothing at all if the scanner reports everything.
expect clean "an ordinary file with no secret in it" \
  "export const RETRIES = 3;"
# The committed fixture. `backend/tests/` has no path entry any more (#1617), so this row is
# exactly what the commit hook meets there: the same six characters must not fire anywhere.
expect clean "the six-character 'sk-ant' test fixture" \
  "monkeypatch.setenv(\"ASSISTANT_API_KEY_ANTHROPIC\", \"sk-ant\");"
# Prose. Documentation naming the prefix is how a rule ends up switched off.
expect clean "documentation naming the sk-ant- prefix" \
  "// An Anthropic key starts with sk-ant-api03- and is 108 characters long."
expect clean "documentation naming the sk-proj- prefix" \
  "// An OpenAI project key starts with sk-proj-, a service-account key with sk-svcacct-."

if [[ $fails -gt 0 ]]; then
  echo "FAIL: $fails secret shape(s) behaved differently than the ruleset promises (#512)." >&2
  exit 1
fi
echo "OK: 7 shapes caught, 2 of them again under backend/tests/, 4 non-secrets left alone."
