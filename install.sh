#!/usr/bin/env bash
set -euo pipefail

# THE INSTALLER, AND THE UPDATER: run again on an installation, it updates it. What it shows is
# six steps and a closing box (#1894, below "The screen and the log"); what the commands print goes
# to a log file.
#
# NOTHING RUNS BEFORE THE LAST LINE. The one-liner pipes this file into bash, which runs what it
# has read while the rest is still downloading, so a connection that broke half-way used to leave
# half an install. Above `main "$@"` this file only defines functions and sets values, so a cut-off
# copy does nothing.
#
# THE STEPS' BODIES START AT COLUMN 0, inside step_check … step_start. The harness in
# backend/tests/test_install_*.py cuts blocks out of this file between lines that stand at column 0
# (a `fi`, a `}`, a step's heading, a pinned version) and runs them under bash with stubs; indenting
# a body into its function would move every one of those lines. For the same reason no step defines
# a function of more than one line: the first `}` at column 0 after a `name() {` is where the
# harness ends it. The marker strings themselves appear nowhere else in this file.

# THE ARGUMENTS (#1894). An optional GitHub Personal Access Token, needed only to install from a
# private fork, is the first argument that is not a flag, or the contents of the file
# `--token-file=PATH` (or BALANCE_GH_TOKEN_FILE) names, which keeps it out of the installer's own
# arguments too; `--verbose` (or BALANCE_VERBOSE=1) shows the commands' output on screen as well as
# in the log. Through the one-liner:
#   wget -qO- https://meetbalance.app/install.sh | bash -s -- --verbose
GH_TOKEN=""
GH_TOKEN_FILE="${BALANCE_GH_TOKEN_FILE:-}"
VERBOSE=""
case "${BALANCE_VERBOSE:-}" in
  "" | 0 | false | no) ;;
  *) VERBOSE=1 ;;
esac
for arg in "$@"; do
  case "$arg" in
    --verbose) VERBOSE=1 ;;
    --token-file=*) GH_TOKEN_FILE="${arg#--token-file=}" ;;
    -*) ;;
    *)
      if [[ -z "$GH_TOKEN" ]]; then
        GH_TOKEN="${arg}"
      fi
      ;;
  esac
done
if [[ -z "$GH_TOKEN" && -n "$GH_TOKEN_FILE" ]]; then
  if [[ ! -r "$GH_TOKEN_FILE" ]]; then
    echo "ERROR: cannot read the token file $GH_TOKEN_FILE." >&2
    exit 1
  fi
  GH_TOKEN="$(<"$GH_TOKEN_FILE")"
fi
GH_TOKEN="${GH_TOKEN//[[:space:]]/}"
if [[ "$GH_TOKEN" == *[[:cntrl:]]* ]]; then
  echo "ERROR: the token holds a control character." >&2
  exit 1
fi
# git's own tracing could print the credential it sends; a run never inherits it.
unset GIT_TRACE_CURL GIT_CURL_VERBOSE GIT_TRACE_REDACT
SUDO=""

# Resolve the directory we're running from ONLY when launched from a real file. When piped
# (`curl … | bash -s --`), BASH_SOURCE[0] is unset and $0 is "bash" — falling back to $0 would
# make ROOT_DIR the *current working directory*. Running the piped installer from /opt/balance
# would then look like a local checkout (ROOT_DIR == INSTALL_DIR) and SKIP the git fetch/reset
# update step, freezing the deployed version. Leave ROOT_DIR empty when piped so we route to the
# clone/update path below regardless of the cwd.
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
  ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || true)"
else
  ROOT_DIR=""
fi
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
INSTALL_DIR="/opt/balance"
FRONTEND_PORT="3000"
REPO_URL_DEFAULT="https://github.com/meetbalance-app/balance"
INSTALL_OWNER="${SUDO_USER:-${USER:-root}}"
INSTALL_GROUP="$INSTALL_OWNER"
PROTECTED_HARDLINKS="/proc/sys/fs/protected_hardlinks"
# The repository a run fetches from, and its credential
REPO_URL="${BALANCE_REPO_URL:-$REPO_URL_DEFAULT}"

# THE REMOTE AN INSTALL LEAVES BEHIND IS THE REPOSITORY IT INSTALLED FROM, minus any credential
# in the URL — never the hard-coded upstream (#755). Which repository a run fetches from:
#   - BALANCE_REPO_URL when it is set, and origin becomes that URL;
#   - else the origin an existing install already has (repo_url_from_existing_origin, run by
#     step 1 before any fetch), unless that is the public repository. A re-run without the
#     variable, the one-liner or /opt/balance/install.sh, used to reset a fork to the public main
#     (#2043). That origin is read raw from .git/config: `git remote get-url` expands an insteadOf
#     rewrite (the deploy key's, docs/self-hosting/updating.md), which would then be persisted;
#   - else the public repository.
# GH_TOKEN is the credential of whichever of these it is when its host is github.com over https
# and its address holds no credential of its own; otherwise a warning says it is not used, and why
# (token_for_repo, #2336).
# "Clone and run" points origin at where that checkout came from (step 3). Only the credential is
# scrubbed, because a token must not be persisted in .git/config. `apply_update.sh` pulls from
# whatever origin is left here, so a private fork still needs a credential the service user can
# read — the installer does not set one up, and says so in docs/self-hosting/updating.md.
strip_url_credentials() {
  # https://TOKEN@host/path and https://user:TOKEN@host/path -> https://host/path.
  # Only http(s) carries a credential in the URL; ssh URLs keep their user (git@host).
  # Without an argument it cleans every URL on every line of its input, a line at a time: the log
  # is written through it (#1894), so a token git prints in a message never reaches the file.
  if [[ $# -gt 0 ]]; then
    printf '%s\n' "$1" | sed -E 's#(https?://)[^/[:space:]]+@#\1#gI'
  else
    sed -u -E 's#(https?://)[^/[:space:]]+@#\1#gI'
  fi
}
# A CREDENTIAL NEVER RIDES IN A URL GIT IS GIVEN. The token, or one inside BALANCE_REPO_URL or an
# existing origin, is taken out of REPO_URL here, and git reads it only from a credential helper
# that reads a file of its own (git_credential_open): never in a command's arguments, so never in
# the process list or a log, and never in .git/config. The helper answers only the protocol and host
# the credential came with. A credential with a control character in it is refused.
GIT_CRED_PROTOCOL="" GIT_CRED_HOST="" GIT_CRED_USER="" GIT_CRED_PASS="" GIT_CRED_DIR=""
GIT_CRED=() GIT_CRED_ENV=()
take_url_credential() {
  local userinfo
  # The userinfo runs to the LAST @ before the host, as git reads it; the scheme in any case.
  [[ "$REPO_URL" =~ ^([Hh][Tt][Tt][Pp][Ss]?)://([^/[:space:]]+)@([^/@[:space:]]+) ]] || return 0
  GIT_CRED_PROTOCOL="${BASH_REMATCH[1],,}"
  userinfo="${BASH_REMATCH[2]}"
  GIT_CRED_HOST="${BASH_REMATCH[3]}"
  if [[ "$userinfo" == *:* ]]; then
    GIT_CRED_USER="${userinfo%%:*}"
    GIT_CRED_PASS="${userinfo#*:}"
  else
    GIT_CRED_USER="x-access-token"
    GIT_CRED_PASS="$userinfo"
  fi
  if [[ "$userinfo" == *\\* || "$userinfo" == *%00* ]]; then
    echo "ERROR: the credential in the repository's address holds a backslash or %00." >&2; exit 1
  fi
  printf -v GIT_CRED_USER '%b' "${GIT_CRED_USER//%/\\x}"
  printf -v GIT_CRED_PASS '%b' "${GIT_CRED_PASS//%/\\x}"
  if [[ "$GIT_CRED_USER$GIT_CRED_PASS" == *[[:cntrl:]]* ]]; then
    echo "ERROR: the credential in the repository's address holds a control character." >&2
    exit 1
  fi
  REPO_URL="$(strip_url_credentials "$REPO_URL")"
}
token_for_repo() {
  [[ -n "$GH_TOKEN" ]] || return 0
  if [[ -n "$GIT_CRED_PASS" ]]; then
    echo "WARNING: the token is not used: the repository's address holds a credential of its own." >&2
  elif [[ "$REPO_URL" =~ ^[Hh][Tt][Tt][Pp][Ss]://([Gg][Ii][Tt][Hh][Uu][Bb]\.[Cc][Oo][Mm])/ ]]; then
    GIT_CRED_PROTOCOL="https" GIT_CRED_HOST="${BASH_REMATCH[1]}" GIT_CRED_USER="x-access-token" GIT_CRED_PASS="$GH_TOKEN"
  else
    echo "WARNING: the token is not used: it is for https://github.com, and the repository is $(printf '%s\n' "$REPO_URL" | sed -E 's#^([a-zA-Z][a-zA-Z0-9+.-]*://)[^/[:space:]]*@#\1#')." >&2
  fi
}
take_url_credential
token_for_repo
REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"
# The second rule above. No git call without a checkout: a new install may not have git yet.
repo_url_from_existing_origin() {
  local origin stripped
  if [[ -n "${BALANCE_REPO_URL:-}" || ! -d "$INSTALL_DIR/.git" ]]; then
    return 0
  fi
  # Bounded (#2731): the file may have become a FIFO since step 1's git_dir_odd looked.
  origin="$(${SUDO} timeout -k 10 120 git config --file "$INSTALL_DIR/.git/config" --get remote.origin.url 2>/dev/null || true)"
  stripped="$(strip_url_credentials "$origin")"
  if [[ -n "$origin" && "${stripped%.git}" != "${REPO_URL_DEFAULT%.git}" ]]; then
    REPO_URL="$origin"
    REPO_URL_PERSISTED="$stripped"
    REPO_URL_FROM_ORIGIN=1
    # A credential the origin holds is its own; GH_TOKEN only where token_for_repo allows it.
    GIT_CRED_PROTOCOL="" GIT_CRED_HOST="" GIT_CRED_USER="" GIT_CRED_PASS=""
    take_url_credential
    token_for_repo
  fi
  return 0
}

# The credential's file and the helper that reads it, once the repository is known: a directory
# only this run's user reads (repo_git hands it to the service user, on_exit removes it), the file
# written by bash itself, so the token is never an argument. GIT_CRED goes before a git command that
# reaches the repository: it empties every helper configured before it, so no other helper is asked
# or stores the token, then names this one. The helper's own text holds the file's path, not the token.
# GIT_CRED_ENV is the same two settings as git's environment form of -c, for `env` to hand on.
git_credential_open() {
  [[ -n "$GIT_CRED_PASS" && -z "$GIT_CRED_DIR" ]] || return 0
  # A fixed base, /run (memory, gone at a reboot) where it can be written: an invoking user's
  # TMPDIR may be closed to the balance user, or hold a quote the helper's quoting would break on.
  local base=/run
  [[ -w "$base" ]] || base=/tmp
  GIT_CRED_DIR="$(mktemp -d "$base/balance-cred.XXXXXX")"
  (umask 077 && printf 'protocol=%s\nhost=%s\nusername=%s\npassword=%s\n' "$GIT_CRED_PROTOCOL" "$GIT_CRED_HOST" \
    "$GIT_CRED_USER" "$GIT_CRED_PASS" >"$GIT_CRED_DIR/credential")
  local helper
  helper="!f() { test \"\$1\" = get || exit 0; p=; h=; \
while IFS= read -r l && test -n \"\$l\"; do case \"\$l\" in protocol=*) p=\"\$l\";; host=*) h=\"\$l\";; esac; done; \
{ IFS= read -r wp; IFS= read -r wh; } <'$GIT_CRED_DIR/credential'; \
if test \"\$p\" = \"\$wp\" && test \"\$h\" = \"\$wh\"; then tail -n +3 '$GIT_CRED_DIR/credential'; fi; }; f"
  GIT_CRED=(-c credential.helper= -c "credential.helper=$helper")
  GIT_CRED_ENV=(GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0=
    GIT_CONFIG_KEY_1=credential.helper "GIT_CONFIG_VALUE_1=$helper")
}

# WHAT IN THE SERVICE USER'S .git WOULD HOLD THE RUN UP (#2261). git opens what that folder holds,
# as whichever user runs it: a FIFO named HEAD or config held root's run until someone wrote to it, a
# link sent the read anywhere, objects/info/alternates to another object store. No clone this
# installer makes holds any of them; hooks/ is left out, since no read runs a hook. Prints what it
# found and succeeds, or fails where there is nothing. `find` lists, it opens no file; a folder it
# cannot list counts as found. `git_dir_odd DIR`
git_dir_odd() {
  local dot="$1/.git" odd
  if ${SUDO} test -L "$dot" || ! ${SUDO} test -d "$dot"; then
    echo "$dot is not a folder"
    return 0
  fi
  if ! odd="$(${SUDO} find "$dot" -path "$dot/hooks" -prune -o ! -type f ! -type d -print -quit 2>/dev/null)"; then
    echo "$dot cannot be listed"
    return 0
  fi
  if [[ -n "$odd" ]]; then
    # The service user chose the name: quoted, so no byte of it reaches the terminal as it is.
    printf '%q is neither a file nor a folder\n' "$odd"
    return 0
  fi
  for odd in "$dot/objects/info/alternates" "$dot/objects/info/http-alternates"; do
    if ${SUDO} test -e "$odd"; then
      echo "$odd names another object store"
      return 0
    fi
  done
  return 1
}

# GIT IN THE INSTALLATION RUNS AS THE SERVICE USER ONCE THAT USER EXISTS (#2190). The repository is
# that user's between runs, and git runs what its configuration names: core.fsmonitor on a status, a
# hook, an upload-pack, core.sshCommand, a credential helper. As root, a process of that user's got
# root at the next run; as that user it gets nothing it did not have, and the deploy key of
# docs/self-hosting/updating.md is that user's anyway. From `/`, the repository named safe for this
# call only, for a clone root made (a git before 2.38 ignores that). `repo_git DIR ARGS…`
# Each call first asks git_dir_odd: nothing in that user's .git may hold the run up (#2261).
# AND EACH CALL HAS A BOUND (#2731). That user can still hold git up after the check: a FIFO made
# between git_dir_odd and git's read, an `include.path` to a FIFO outside .git, a core.fsmonitor or
# core.sshCommand command that never ends. So a call ends at its bound, killed by root's `timeout`
# around runuser (a bound that ran as that user, that user could stop), says so and fails: 120
# seconds for a call that stays on this box, 600 for a fetch, the one call that reaches the network.
# runuser hands the TERM on and the group goes with it. EVERY COMMAND OF THAT USER'S STARTS IN A
# SESSION OF ITS OWN, ITS INPUT NOT ROOT'S TERMINAL (#2733), here and at each `runuser -u` below:
# runuser keeps root's controlling terminal, and a hook of that user's tree could push keystrokes
# into root's shell with it (TIOCSTI). `setsid -w` waits for the exit status, and stands outside
# `timeout`, whose kill then reaches the new session's whole group; an ssh that would ask on a
# terminal finds none (the deploy key's set-up asks nothing). git's output goes to a file of root's and is
# read after the call: a process of that user's could hold a pipe open past the kill, not a file. Its
# errors to a second one, shown on stderr after the call (#2736): on root's terminal, the stderr of
# that user's git was a descriptor through which a process of that user's could read what root types.
# A file of root's it cannot make runs no git. As
# that user a local call reads no system or global configuration and runs no fsmonitor and no ssh
# command; a fetch keeps core.sshCommand, which is how the deploy key is set up. No include in the
# repository's own configuration: git reads one at every start, whatever the command.
repo_git() {
  local dir="$1" odd sub=1 seconds=120 config=(GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null)
  local quiet=(-c core.fsmonitor= -c core.sshCommand=) file found status=0 out err
  shift
  # The command, past the `-c NAME=VALUE` pairs before it (GIT_CRED's).
  while [[ "${!sub:-}" == -c ]]; do sub=$((sub + 2)); done
  if [[ "${!sub:-}" == fetch ]]; then
    seconds=600 config=() quiet=(-c core.fsmonitor=)
  fi
  out="$(mktemp)" || return 1
  if ! err="$(mktemp)"; then
    rm -f "$out"
    return 1
  fi
  if id -u balance >/dev/null 2>&1; then
    if odd="$(git_dir_odd "$dir")"; then
      echo "ERROR: $odd: git would wait on it or read past the repository, so this run reads nothing there." >&2
      rm -f "$out" "$err"
      return 1
    fi
    # Read as data, from `/`, as that user: `--file` follows no include, and no repository is opened.
    for file in "$dir/.git/config" "$dir/.git/config.worktree"; do
      (cd / && ${SUDO} setsid -w timeout -k 10 120 runuser -u balance -- env GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
        git config --file "$file" --name-only --get-regexp '^include(if\..*)?\.path$' </dev/null) >"$out" 2>/dev/null 3>&- 4>&- || status=$?
      found="$(head -n 1 "$out")"
      # git says 0 with the names it found, 1 when none; anything else is no answer.
      if [[ -n "$found" ]] || (( status > 1 )); then
        if [[ -n "$found" ]]; then
          printf 'ERROR: %q names another file for git to read (%q): git reads it at every start, so this run reads nothing there.\n' \
            "$file" "$found" >&2
        else
          printf 'ERROR: git could not read %q as configuration within 120 seconds (exit %d), so this run reads nothing there.\n' \
            "$file" "$status" >&2
        fi
        rm -f "$out" "$err"
        return 1
      fi
      status=0
    done
    # balance may read the credential, never replace it: the directory stays the run's own.
    if [[ -n "${GIT_CRED_DIR:-}" ]]; then
      ${SUDO} chmod 0711 "$GIT_CRED_DIR"
      ${SUDO} chgrp balance "$GIT_CRED_DIR/credential"
      ${SUDO} chmod 0440 "$GIT_CRED_DIR/credential"
    fi
    # Its input is /dev/null: neither root's terminal nor what a loop of root's reads (the tag lists).
    # Only a call that names REPO_GIT_INPUT=1 is fed (`cat-file --batch`).
    (cd / && if [[ -z "${REPO_GIT_INPUT:-}" ]]; then exec </dev/null; fi \
      && ${SUDO} setsid -w timeout -k 10 "$seconds" runuser -u balance -- env "${config[@]}" GIT_TERMINAL_PROMPT=0 \
      git -c safe.directory="$dir" "${quiet[@]}" -C "$dir" "$@") >"$out" 2>"$err" 3>&- 4>&- || status=$?
  else
    # No service user yet (a first install): root's git, the repository named safe for this call
    # only, since the checkout it runs from may be its operator's (#2190 dropped the system entry).
    # Its own configuration stays: a git before 2.38 knows a safe.directory only from there.
    ${SUDO} timeout -k 10 "$seconds" env GIT_TERMINAL_PROMPT=0 git -c safe.directory="$dir" "${quiet[@]}" -C "$dir" "$@" \
      >"$out" || status=$?
  fi
  cat "$out"
  cat "$err" >&2
  rm -f "$out" "$err"
  if (( status == 124 || status == 137 )); then
    echo "ERROR: git ${!sub:-} in $dir did not end within $seconds seconds: something in that repository or its" >&2
    echo "       configuration holds git up (a FIFO, an include, a command it runs), so this run stops reading there." >&2
  fi
  return "$status"
}

# Step 3's git writes as that user, so the installation is its own first: a run that stopped between
# step 3 and step 6 left it to this run's owner.
repo_back_to_the_service_user() {
  local uid
  uid="$(id -u balance 2>/dev/null)" || return 0
  if [[ -n "$(${SUDO} find "$INSTALL_DIR" ! -user "$uid" -print -quit)" ]]; then
    ${SUDO} chown -R balance:balance "$INSTALL_DIR"
  fi
}

# ROOT BUILDS ONLY THE CODE IT READ ITSELF (#2220). The service user's configuration decides more
# than what its git runs: where the fetch goes (`url.<x>.insteadOf`, a fetch refspec), where the
# reset writes (`core.worktree`), which files a status calls clean (the skip-worktree bit, an
# fsmonitor), and a hook may rewrite a file after the reset; steps 4 to 6 built and ran what that
# left as root. So root takes an anchor of its own: where main is at the repository (ANCHOR_TIPS,
# from its own `ls-remote`, or from its own fresh clone), the commits from there down to HEAD, each
# hashed by root, and HEAD's tree from them (ANCHOR_TREE). After the hand-over it hashes the work
# tree at that tree's paths into an index of its own, and the run goes on only on a match. Of the
# installation's git root takes nothing but objects it hashes. ANCHOR_DIR holds what it read.
# REPO_URL_FROM_ORIGIN: the URL came from the installation's own configuration, which anchors nothing.
# ANCHOR_HEAD: the commit whose tree ANCHOR_TREE is, which the landing's pages name (#2284).
ANCHOR_DIR=""
ANCHOR_TIPS=""
ANCHOR_TREE=""
ANCHOR_HEAD=""
REPO_URL_FROM_ORIGIN=""

# Root's git with no configuration but that of a repository it names: no system or global file, a
# home of its own, from `/`, never asking. `anchor_git ARGS…`
anchor_git() {
  (cd / && ${SUDO} env GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null HOME="$ANCHOR_DIR" GIT_TERMINAL_PROMPT=0 \
    GIT_ASKPASS=/bin/false SSH_ASKPASS=/bin/false git "$@")
}

# HEAD's tree, or nothing: the commits from ANCHOR_TIPS down, read as the service user, are hashed
# by root's python3, which follows only a parent a hashed commit names. Into ANCHOR_DIR/releases go
# the tags root read (#2233) that main holds, with their notes on main's newest tip where it has any
# (its trees hashed too), newest first, each with whether HEAD holds it, then whether HEAD is main.
# Not written where a commit is missing between main and a tag, or a tree of the notes.
anchor_tree_of_head() {
  local head read_tips tips=() tip
  rm -f "$ANCHOR_DIR/releases" "$ANCHOR_DIR/head"
  head="$(repo_git "$INSTALL_DIR" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null)" || return 0
  # Read back only once the tree below came out of it (anchor_read).
  printf '%s\n' "$head" >"$ANCHOR_DIR/head"
  # One tip the clone does not hold would empty the whole walk (#2261): it walks from the others, and
  # says which it left out. Walking from fewer tips only finds fewer commits on main.
  read -ra read_tips <<<"$ANCHOR_TIPS"
  for tip in "${read_tips[@]}"; do
    if repo_git "$INSTALL_DIR" cat-file -e "$tip^{commit}" 2>/dev/null; then
      tips+=("$tip")
    else
      echo "  · the installation's clone does not hold $tip, a commit of main root read; the anchor leaves it out." >&2
    fi
  done
  ((${#tips[@]})) || return 0
  { repo_git "$INSTALL_DIR" rev-list "${tips[@]}" 2>/dev/null || true; } >"$ANCHOR_DIR/commits"
  printf '%s^{tree}\n%s:docs\n%s:docs/releases\n' "${tips[-1]}" "${tips[-1]}" "${tips[-1]}" >>"$ANCHOR_DIR/commits"
  { REPO_GIT_INPUT=1 repo_git "$INSTALL_DIR" cat-file --batch <"$ANCHOR_DIR/commits" 2>/dev/null || true; } >"$ANCHOR_DIR/objects"
  python3 -I - "$ANCHOR_DIR" "$head" "${tips[@]}" <<'PY' || true
import hashlib, re, sys
anchor, head, tips = sys.argv[1], sys.argv[2], sys.argv[3:]
data, objects, pos = open(anchor + "/objects", "rb").read(), {}, 0
while (end := data.find(b"\n", pos)) >= 0:
    fields, pos = data[pos:end].split(), end + 1
    if len(fields) != 3:
        continue
    size = int(fields[2])
    body, pos = data[pos:pos + size], pos + size + 1
    if hashlib.sha1(b"%s %d\0" % (fields[1], size) + body).hexdigest() == fields[0].decode():
        objects[fields[0].decode()] = (fields[1], body)
commits = {sha: body.split(b"\n\n", 1)[0].split(b"\n") for sha, (kind, body) in objects.items() if kind == b"commit"}
def walk(todo):
    seen, gap = set(), False
    while todo:
        sha = todo.pop()
        if sha in seen:
            continue
        if sha not in commits:
            gap = True
            continue
        seen.add(sha)
        todo += [line[7:].decode() for line in commits[sha] if line.startswith(b"parent ")]
    return seen, gap
def entries(sha):
    kind, body = objects[sha]
    out, i = {}, 0
    while kind == b"tree" and i < len(body):
        space, end = body.index(b" ", i), body.index(b"\0", i)
        out[body[space + 1:end]], i = (body[i:space], body[end + 1:end + 21].hex()), end + 21
    return out
on_main, gap = walk(list(tips))
if head not in on_main or not commits[head][0].startswith(b"tree "):
    sys.exit()
print(commits[head][0][5:].decode(), flush=True)
try:
    tags = {name: sha for name, sha in map(str.split, open(anchor + "/tags")) if re.fullmatch(r"v\d+\.\d+\.\d+", name)}
    if gap and not set(tags.values()) <= on_main:
        sys.exit()
    level = entries(commits[tips[-1]][0][5:].decode())
    for part in (b"docs", b"releases"):
        mode, sha = level.get(part, (b"", ""))
        level = entries(sha) if mode == b"40000" else {}
    noted = {name[:-3].decode() for name in level if re.fullmatch(rb"v\d+\.\d+\.\d+\.md", name)}
    held = walk([head])[0]
    lines = [f"{name} {int(tags[name] in held)}\n"
             for name in sorted(tags, key=lambda name: [int(n) for n in name[1:].split(".")], reverse=True)
             if tags[name] in on_main and (not noted or name in noted)]
    open(anchor + "/releases", "w").writelines(lines + [f"main {int(head in tips)}\n"])
except (OSError, KeyError, ValueError):
    pass
PY
}

# Where main is at the repository, read by root, added to ANCHOR_TIPS, and its release tags, each as
# the commit it names (ANCHOR_DIR/tags, #2233), in the same read. Step 3 asks before the service
# user's git fetches anything, so a run that cannot take it changes nothing; says why.
anchor_remote_tip() {
  local refs tip
  [[ -n "$ANCHOR_DIR" ]] || ANCHOR_DIR="$(mktemp -d)"
  if [[ -n "$REPO_URL_FROM_ORIGIN" ]]; then
    echo "ERROR: this installation fetches from $REPO_URL_PERSISTED because its own git configuration says so," >&2
    echo "       and that configuration is the service user's to change: root builds nothing it names. If it" >&2
    echo "       is your repository, name it: BALANCE_REPO_URL=$REPO_URL_PERSISTED in the installer's environment." >&2
    return 1
  fi
  refs="$(anchor_git "${GIT_CRED[@]}" ls-remote -- "$REPO_URL" refs/heads/main 'refs/tags/v*' 2>/dev/null)" || refs=""
  tip="$(awk '$2 == "refs/heads/main" { print $1; exit }' <<<"$refs")"
  if [[ ! "$tip" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ERROR: root could not read where main is at $REPO_URL_PERSISTED itself, and builds nothing the service" >&2
    echo "       user fetched without that. A private repository: give the installer a token as its first" >&2
    echo "       argument (docs/self-hosting/updating.md, \"Read access for the service user\")." >&2
    return 1
  fi
  ANCHOR_TIPS="${ANCHOR_TIPS:+$ANCHOR_TIPS }$tip"
  # An annotated tag's commit is on the `^{}` line after it.
  awk '$2 ~ /^refs\/tags\// { name = substr($2, 11); sub(/\^\{\}$/, "", name); commit[name] = $1 }
    END { for (name in commit) print name, commit[name] }' <<<"$refs" >"$ANCHOR_DIR/tags"
  # The first read's tags stay beside it: a release it lacks was tagged while this run went on (#2261).
  [[ -f "$ANCHOR_DIR/tags.first" ]] || cp "$ANCHOR_DIR/tags" "$ANCHOR_DIR/tags.first"
}

# Step 3's anchor, read before the hand-over, while the repository is still the service user's.
# Says why, and fails, where root cannot take one. Main is read again: it may have moved on since.
anchor_read() {
  [[ -n "$ANCHOR_DIR" ]] || ANCHOR_DIR="$(mktemp -d)"
  if [[ -z "$ANCHOR_TIPS" ]]; then
    anchor_remote_tip || return 1
  else
    anchor_remote_tip 2>/dev/null || true
  fi
  ANCHOR_TREE="$(anchor_tree_of_head)"
  if [[ ! "$ANCHOR_TREE" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ERROR: the commit $INSTALL_DIR is on is not main at $REPO_URL_PERSISTED, nor a commit before it, so the" >&2
    echo "       service user's git configuration took it there; this run builds nothing. Remove what is not yours" >&2
    echo "       from $INSTALL_DIR/.git/config and its hooks and run it again (also when main moved on meanwhile)." >&2
    return 1
  fi
  # NOT OLDER THAN THE RELEASE ROOT READ (#2233). Which commit step 3 resets to, the service user's
  # repository says (its tags, its origin/main), and one further back ran an older release's scripts
  # as root. So HEAD is the release install_target's rule means, on what root read itself (newest
  # first, the first published, else the newest), or a commit after it on main, as an installation
  # that followed main stays on; without a release, main.
  local version holds meant="" held=""
  if [[ ! -f "$ANCHOR_DIR/releases" ]]; then
    echo "ERROR: root could not read the release tags at $REPO_URL_PERSISTED itself, nor where they stand in" >&2
    echo "       $INSTALL_DIR, so it cannot tell which release this run is for; it builds nothing. Run it again" >&2
    echo "       once the repository can be reached." >&2
    return 1
  fi
  while read -r version holds; do
    if [[ "$version" == main ]]; then
      [[ -n "$meant" ]] || { meant=main; held="$holds"; }
      break
    fi
    [[ -n "$meant" ]] || { meant="$version"; held="$holds"; }
    if release_published "${version#v}"; then
      meant="$version" held="$holds"
      break
    fi
  done <"$ANCHOR_DIR/releases"
  if [[ "$held" != 1 ]]; then
    # NAMED AS MEASURED (#2261): a release root's first read, before the fetch, did not hold was
    # tagged during this run, and the fetch could not have brought it; that is no configuration's doing.
    if [[ "$meant" != main && -f "$ANCHOR_DIR/tags.first" ]] \
      && ! awk -v name="$meant" '$1 == name { found = 1 } END { exit !found }' "$ANCHOR_DIR/tags.first"; then
      echo "ERROR: $meant was released at $REPO_URL_PERSISTED while this run was fetching, so the commit $INSTALL_DIR" >&2
      echo "       is on is older than the release root reads now; this run builds nothing. Run it again." >&2
      return 1
    fi
    if [[ "$meant" == main ]]; then
      echo "ERROR: the commit $INSTALL_DIR is on is not main at $REPO_URL_PERSISTED, which has no release, so the" >&2
    else
      echo "ERROR: the commit $INSTALL_DIR is on is older than $meant, the release root reads at $REPO_URL_PERSISTED, so the" >&2
    fi
    echo "       service user's git configuration took it there; this run builds nothing. Remove what is not yours" >&2
    echo "       from $INSTALL_DIR/.git/config and its hooks and run it again (also when main moved on meanwhile)." >&2
    return 1
  fi
  repo_git "$INSTALL_DIR" ls-tree -r -z --name-only --full-tree "$ANCHOR_TREE" >"$ANCHOR_DIR/paths" || return 1
  ANCHOR_HEAD="$(cat "$ANCHOR_DIR/head")"
}

# Why the work tree is not ANCHOR_TREE, or nothing: root hashes the files at its paths into an index
# of its own (it writes no object and reads none of the installation's configuration). Root's
# python3 hashes the bytes as they lie, never git: git converts a file by any `.gitattributes`
# (eol, working-tree-encoding), an untracked one the service user left too, before it hashes it.
# A path under a symlinked folder, or one that is no file nor symlink, fails the match.
anchor_tree_refusal() {
  local tree index="$ANCHOR_DIR/hashed" refusal="a tracked file in $INSTALL_DIR is not what the commit it is on holds"
  [[ -n "$ANCHOR_DIR" && -n "$ANCHOR_TREE" ]] || { echo "root took no anchor in step 3"; return 0; }
  ${SUDO} rm -rf "$index"
  ${SUDO} python3 -I - "$INSTALL_DIR" "$ANCHOR_DIR/paths" >"$ANCHOR_DIR/blobs" 2>/dev/null <<'PY' || { echo "$refusal"; return 0; }
import hashlib, os, stat, sys
top, folders, out = os.fsencode(sys.argv[1]), set(), sys.stdout.buffer
for path in filter(None, open(sys.argv[2], "rb").read().split(b"\0")):
    parts = path.split(b"/")
    for depth in range(1, len(parts)):
        folder = b"/".join(parts[:depth])
        if folder not in folders:
            if not stat.S_ISDIR(os.lstat(os.path.join(top, folder)).st_mode):
                sys.exit(1)
            folders.add(folder)
    full = os.path.join(top, path)
    if stat.S_ISLNK(os.lstat(full).st_mode):
        mode, data = 0o120000, os.readlink(full)
    else:
        with open(os.open(full, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode):
                sys.exit(1)
            mode, data = 0o100755 if info.st_mode & stat.S_IXUSR else 0o100644, file.read()
    out.write(b"%o %s\t%s\0" % (mode, hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest().encode(), path))
PY
  if anchor_git init -q "$index" \
    && anchor_git --git-dir="$index/.git" update-index -z --index-info <"$ANCHOR_DIR/blobs" >/dev/null 2>&1 \
    && tree="$(anchor_git --git-dir="$index/.git" write-tree --missing-ok)" \
    && [[ "$tree" == "$ANCHOR_TREE" ]]; then
    return 0
  fi
  echo "$refusal"
}

# THE SERVICE USER'S PROCESSES END BEFORE ITS FOLDERS GO TO ROOT (#2220). One it started with setsid
# (`systemd-run --user`, a lingering session, a child of step 4's Python) outlives `runuser`, and kept
# writing into a folder the chown handed to root, through a descriptor it opened before. Its user
# manager is stopped first and started again when the run ends (on_exit); the rest is killed.
USER_MANAGER=""
end_service_user_processes() {
  local uid
  uid="$(id -u balance 2>/dev/null)" || return 0
  [[ "$uid" =~ ^[0-9]+$ && "$uid" != 0 ]] || return 0
  if [[ -z "$USER_MANAGER" ]] && ${SUDO} systemctl is-active --quiet "user@$uid.service" 2>/dev/null; then
    USER_MANAGER="user@$uid.service"
    ${SUDO} systemctl stop "$USER_MANAGER" 2>/dev/null || true
  fi
  for _ in $(seq 1 50); do
    if ! ps -u "$uid" -o stat= 2>/dev/null | grep -qv '^Z'; then
      return 0
    fi
    ${SUDO} pkill -KILL -u "$uid" 2>/dev/null || true
    sleep 0.1
  done
  echo "ERROR: processes of the service user still run after five seconds of killing them; nothing was handed over." >&2
  return 1
}

# A command of step 5's as BUILD_AS, with what this run sets for the builds after its `env`
# (#2220): sudo's env_reset drops every variable set or exported in front of it, so the memory
# cap, the browser path, the operator's VITE_ values and the caller's NAME=value pairs go in there.
build_as() {
  local name pass=()
  for name in $(compgen -e); do
    case "$name" in
      NODE_OPTIONS | PLAYWRIGHT_BROWSERS_PATH | VITE_*) pass+=("$name=${!name}") ;;
    esac
  done
  if [[ ${#BUILD_AS[@]} -gt 0 ]]; then
    "${BUILD_AS[@]}" ${pass[@]+"${pass[@]}"} "$@" </dev/null
  else
    env "$@"
  fi
}

ensure_cmd() {
  local cmd="$1"
  local hint="$2"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Missing required command: $cmd" >&2
    echo "$hint" >&2
    exit 1
  fi
}

# THE NODE FLOOR, STATED ONCE. `scripts/check_node_floor.py` reads these two lines and holds the
# NodeSource channel below and every `node-version:` pin in .github/workflows/ to them, because
# before 5 September 2026 those six places could not see each other and all six were green while
# disagreeing.
#
# WHY A MINOR AND NOT JUST A MAJOR. The old check compared the major alone and therefore accepted
# Node 20.0 while the toolchain needed 20.19 — 56 locked packages declare
# `^20.19.0 || >=22.12.0`. Under 24 the binding constraint is jsdom's `^24.15.0`. A major-only
# floor lets a box install cleanly and then fail the landing build, which is a worse failure than
# being refused at the door.
NODE_FLOOR_MAJOR=24
NODE_FLOOR_MINOR=15

node_major() {
  node -v | sed 's/^v//; s/\..*$//'
}

node_minor() {
  node -v | sed 's/^v[0-9]*\.//; s/\..*$//'
}

# True when the installed Node is below the floor. Anything at or above it is left alone: this is a
# minimum, not a pin — a self-hoster already on a newer major is never downgraded.
node_below_floor() {
  local major minor
  major="$(node_major)"
  minor="$(node_minor)"
  if [[ "$major" -lt "$NODE_FLOOR_MAJOR" ]]; then
    return 0
  fi
  if [[ "$major" -eq "$NODE_FLOOR_MAJOR" && "$minor" -lt "$NODE_FLOOR_MINOR" ]]; then
    return 0
  fi
  return 1
}

log_step() {
  echo
  echo "==> $1"
}

# APT ASKS NOTHING. What the steps print goes to the log (#1894) while stdin stays the terminal the
# installer was started from, so a question an apt run puts would be written where nobody sees it,
# and the run would wait for its answer behind a spinner that keeps turning: dpkg's about a config
# file the admin edited ("*** sudoers (Y/I/N/O/D/Z) [default=N] ?"), debconf's (tzdata's area),
# needrestart's (which services to restart). Step 2's apt-get runs go through here; Playwright's,
# in step 5, gets the two variables and /dev/null in scripts/install_pdf_renderer_deps.sh. Here
# debconf takes its default, dpkg keeps the admin's own config file where one was edited (its own
# default, N) and installs the package's where none was, and needrestart only lists, in the log,
# what still runs on an old library, because restarting services the installer does not own is the
# operator's call. Anything that would still ask reads /dev/null and fails into the error box
# instead of waiting. `env` carries the two variables past sudo, which resets the environment.
apt_get() {
  ${SUDO} env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get \
    -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "$@" </dev/null
}

resolve_frontend_host() {
  local candidate
  for candidate in \
    "$(hostname -I 2>/dev/null | awk '{print $1}')" \
    "$(hostname -f 2>/dev/null)" \
    "$(hostname 2>/dev/null)"; do
    if [[ -n "$candidate" ]] && [[ "$candidate" != localhost* ]] && [[ "$candidate" != 127.0.0.1 ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

# THE NAME THE DASHBOARD'S CERTIFICATE CARRIES (#1764). Passkeys need a NAME — a browser refuses an
# address as the relying party — so an address is never the answer: BALANCE_TLS_NAME when the
# operator gives one (a name in the router's DNS, say), else the host the dashboard is announced on
# when that is a name, else this machine's mDNS name, <hostname>.local. A host of one label is a
# name only where the authority already carries it: a new one takes two labels or more (#1998).
tls_name_for() {
  local host="$1" short
  if [[ -n "${BALANCE_TLS_NAME:-}" ]]; then
    printf '%s\n' "$BALANCE_TLS_NAME"
    return 0
  fi
  if [[ -n "$host" && ! "$host" =~ ^[0-9.]+$ && "$host" != *:* && "$host" != localhost* ]] \
    && { [[ "$host" == *.* ]] || grep -qxF "DNS:$host" "${TLS_DIR:-}/names" 2>/dev/null; }; then
    printf '%s\n' "$host"
    return 0
  fi
  short="$(hostname -s 2>/dev/null || true)"
  if [[ -z "$short" || "$short" == localhost* ]]; then
    short="balance"
  fi
  printf '%s.local\n' "$short"
}

# THE PROXIES THIS BOX IS REACHED THROUGH (#1814): the entries of TRUSTED_PROXY_IPS in backend/.env
# that are not the box itself, one per line. Loopback is `::1`, `::1/128`, `localhost` or an entry
# starting with `127.`; spaces around an entry and empty entries do not count. An operator who puts
# a reverse proxy in front names it there anyway (docs/self-hosting/expose.md), so an entry off the
# box says the proxy does TLS and visitors arrive by the proxy's name. The line is read as the
# backend reads it (env_last).
proxies_outside_the_box() {
  local value entry
  value="$(env_last TRUSTED_PROXY_IPS)"
  while IFS= read -r entry; do
    entry="${entry#"${entry%%[![:space:]]*}"}"
    entry="${entry%"${entry##*[![:space:]]}"}"
    case "$entry" in
      '' | '::1' | '::1/128' | localhost | 127.*) ;;
      *) printf '%s\n' "$entry" ;;
    esac
  done < <(printf '%s\n' "$value" | tr ',' '\n')
}

# `env_value FILE NAME`: THE VALUE THE APP READS FOR NAME IN FILE (#2221, #2238), by its rule
# (python-dotenv without expansion, names in any case), read as one text as it reads it: a value in
# quotes may run over lines, and what it holds is no line of its own; in double quotes `\n`, `\t`,
# `\"`, `\'`, `\\` and the other C escapes are decoded, in single quotes only `\'` and `\\`; else the
# value ends at a ` #` comment. A line it cannot parse counts for nothing. Of the spellings of NAME,
# the one whose first line comes last wins, at its own last line (N=a, n=b, N=c reads b), and a bare
# NAME without `=` unsets it. Nothing where no line names it. A
# `^NAME=` match missed an `export SECRET_KEY=` line, and this script wrote a new key after it,
# which the app then read. database_path.sh, apply_update.sh, smoke_check.sh and install.sh carry
# these lines alike, and backend/tests/test_env_readers_read_as_the_app.py holds each to the app's
# reading.
env_value() {
  ${SUDO} awk -v want="$2" '
    function peek() { return col <= length(L[li]) ? substr(L[li], col, 1) : "\n" }
    function eat(re,   w) {
      w = substr(L[li], col) "\n"
      if (!match(w, re)) return 0
      tok = substr(w, 1, RLENGTH); col += RLENGTH
      if (col > length(L[li]) + 1) { li++; col = 1 }
      return 1
    }
    function quoted(q, escapes, least,   i, j, k, c) {
      i = li; j = col + 1
      while (i <= m) {
        c = j <= length(L[i]) ? substr(L[i], j, 1) : "\n"
        if (c == "\\" && escapes) j++
        else if (c == q) break
        if (++j > length(L[i]) + 1) { i++; j = 1 }
      }
      if (i > m || (i == li && j - col - 1 < least)) return 0
      if (i == li) tok = substr(L[li], col + 1, j - col - 1)
      else {
        tok = substr(L[li], col + 1) "\n"
        for (k = li + 1; k < i; k++) tok = tok L[k] "\n"
        tok = tok substr(L[i], 1, j - 1)
      }
      li = i; col = j + 1
      return 1
    }
    function unescape(v, escapes,   out, i, k) {
      out = ""
      for (i = 1; i <= length(v); i++) {
        k = (i < length(v) && substr(v, i, 1) == "\\") ? index(substr(keys, 1, escapes), substr(v, i + 1, 1)) : 0
        if (k > 0) { out = out substr(chars, k, 1); i++ } else out = out substr(v, i, 1)
      }
      return out
    }
    BEGIN { want = tolower(want); keys = "\\\047\"abfnrtv"; chars = "\\\047\"\a\b\f\n\r\t\v"; bom = "\357\273\277"; ws = "([ \t\f\v]|\302\240)" }
    {
      line = $0
      if (NR == 1 && index(line, bom) == 1) line = substr(line, length(bom) + 1)
      sub(/\r$/, "", line)
      k = split(line, part, "\r")
      if (k == 0) L[++m] = ""
      for (i = 1; i <= k; i++) L[++m] = part[i]
    }
    END {
      li = 1; col = 1
      while (li <= m) {
        while (li <= m && eat("^([ \t\f\v\n]|\302\240)+")) continue
        if (li > m) break
        eat("^(export" ws "+)?")
        key = ""; named = 0; err = 0; has = 0; value = ""
        c = peek()
        if (c == "\047") {
          if (quoted(c, 0, 1)) { key = tok; named = 1 } else err = 1
        } else if (c != "#") {
          if (eat("^[^=# \t\f\v\n]+")) {
            # The name ends at a non-breaking space too, as the app reads it: under mawk the bracket takes in its two bytes.
            cut = index(tok, "\302\240")
            if (cut) { col -= length(tok) - cut + 1; tok = substr(tok, 1, cut - 1) }
            key = tok; named = 1
          } else err = 1
        }
        if (!err) {
          eat("^" ws "*")
          if (peek() == "=") {
            eat("^=" ws "*"); has = 1; c = peek()
            if (c == "#" && length(tok) > 1) {
              # A space and then a hash after the sign: an empty value and a comment, as python-dotenv 1.2.4 reads it (#2365).
            } else if (c == "\"" || c == "\047") {
              if (quoted(c, 1, 0)) value = unescape(tok, c == "\"" ? 10 : 2); else err = 1
            } else if (c != "\n") {
              eat("^[^\n]*"); value = tok
              sub(ws "+#.*$", "", value); sub(ws "+$", "", value)
            }
          }
        }
        if (!err) eat("^(" ws "*#[^\n]*)?")
        if (err || !eat("^" ws "*\n")) { eat("^[^\n]*\n?"); continue }
        if (!named || tolower(key) != want) continue
        if (!(key in has_line)) last = key
        has_line[key] = has; got[key] = value
      }
      if (last != "" && has_line[last]) print got[last]
    }
  ' "$1" 2>/dev/null || true
}

# THE VALUE THE APP READS for a name in backend/.env, as systemd and the backend read it (#1997):
# quotes around it are not part of it.
env_last() {
  env_value "$BACKEND_DIR/.env" "$1"
}

# Whether backend/.env sets NAME to the empty value, read as the app reads it (env_last): an
# `export` or lower-case spelling counts, a later line wins, and no line or a bare NAME is not it.
env_set_empty() {
  [[ "$(env_last "$1"; printf .)" == $'\n.' ]]
}

# LOCAL TLS OFF IS ALL THREE LINES EMPTY (the demo server, 30 September 2026). The frontend refuses
# a certificate without its key, or a key without its certificate, and restarts until someone reads
# its journal: a box that had local TLS and moved behind a proxy was left with TLS_CERT_FILE empty
# and the key and authority still named. Every line of each name is emptied, so no earlier line
# survives a later one.
local_tls_off() {
  local key
  for key in TLS_CERT_FILE TLS_KEY_FILE TLS_CA_FILE; do
    env_after_hardening set "$BACKEND_DIR/.env" "$key" ""
  done
}

# A SHORT COMMAND OF ANOTHER USER'S, ITS OUTPUT THROUGH ROOT (#2738), as repo_git's git (#2736) and the
# updater's owner_output_via_root: an interactive shell opens its terminal for reading and writing,
# so through a command's stdout or stderr a process of that user's could read what root types while
# it runs. Its stdout and its stderr go to two files of root's, shown after it ends, each on its own
# stream; its input stays the caller's, and fd 3 and 4, which ui_init keeps on root's terminal, are
# closed for it (#2744), in a subshell, so a trap of this run's still has them. A file root cannot make runs nothing and fails: no command on root's
# terminal in its place. For the passkeys read, the pre-upgrade copy and step 4's short
# commands (backend_run, #2744), which need no live output; the builds keep root's terminal
# (docs/rules/security.md).
owner_output_via_root() {
  local out err status=0
  out="$(mktemp)" || return 1
  if ! err="$(mktemp)"; then
    rm -f "$out"
    return 1
  fi
  ("$@") >"$out" 2>"$err" 3>&- 4>&- || status=$?
  cat "$out"
  cat "$err" >&2
  rm -f "$out" "$err"
  return "$status"
}

# HOW MANY PASSKEYS THIS INSTALLATION HOLDS (#1814): the rows of auth_webauthn_credentials in the
# database DATABASE_URL in backend/.env names, read as the app reads it (env_last, #2221)
# (backend/data/balance.db when it names none; a relative path is the service's, from backend/),
# opened read-only. Prints a number, or prints nothing and fails when the count cannot be read — a
# database that is not SQLite, no such table, a file it cannot open — which the caller treats as
# unknown. No database yet is zero passkeys. Run as the service user, whose files these are, so no
# root process opens the live database. Only a SQLite file's address goes on the command line: any
# other names a server, and may carry its password.
passkeys_on_record() {
  local url
  url="$(env_last DATABASE_URL)"
  case "$url" in
    "" | sqlite*:///*) ;;
    *) return 1 ;;
  esac
  owner_output_via_root ${SUDO} setsid -w runuser -u balance -- "$BACKEND_DIR/.venv/bin/python" - "$BACKEND_DIR" "$url" <<'PY'
import os
import sqlite3
import sys
from urllib.parse import quote

backend, url = sys.argv[1:3]
if not url:
    path = os.path.join(backend, "data", "balance.db")
else:
    path = os.path.join(backend, url.split(":///", 1)[1].split("?", 1)[0])
try:
    os.stat(path)
except FileNotFoundError:
    print(0)
    sys.exit(0)
with sqlite3.connect(f"file:{quote(path)}?mode=ro", uri=True) as db:
    print(db.execute("SELECT COUNT(*) FROM auth_webauthn_credentials").fetchone()[0])
PY
}

generate_secret() {
  if command -v python3 >/dev/null 2>&1; then
    # -I (#2190): without it the working directory comes first on sys.path, and a secrets.py there
    # (an installer started from a checkout the service user owns) was root's import.
    python3 -I - <<'PY'
import secrets
print(secrets.token_hex(32))
PY
    return
  fi

  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
    return
  fi

  echo "Unable to generate SECRET_KEY automatically (python3/openssl missing)." >&2
  exit 1
}

# A SETTING IS ONE LINE, SPELLED AS THE APP SPELLS IT (#1739, #1998). The writers below used sed,
# which read the value as a replacement (`&` put the old line back, `|` ended the command), and
# appended whatever came, a line break included: a second setting. `env_write MODE FILE KEY VALUE`
# is the rule of backend/app/core/env_lines.py, held to it by tests/test_env_writers_keep_one_line.py:
# a value with a control character is refused; one with a space, `#`, a tab or a quote is quoted,
# its backslashes escaped (an empty one stays `KEY=`, as local TLS is turned off); the file is split
# at line ends only, and every line of KEY gets the value. A line names KEY as the app reads it,
# with or without `export ` and in any case (#2221), FOUND BY THE APP'S OWN PARSE (#2261): the whole
# text is read as python-dotenv reads it (env_value's grammar), so a line inside another key's quoted
# value that looks like `KEY=…` is no line of KEY's and is left as it is, and a value of KEY that
# runs over lines is replaced whole. MODE `set` replaces or appends,
# `if-absent` appends only where no line names KEY, `if-missing` also fills lines with nothing on
# them, `last` replaces only the line the app reads (a later line of KEY wins), `fill` is `set` for a
# key the app reads no value of, and refuses while a line of KEY still, by its look alone,
# holds one (#2238): a later bare KEY, or a quote opened above, hides it from the app, and `set`
# overwrote the one key the data is encrypted under. Root's own python3 -I runs it, never a file of this tree, which the service user owns. As
# `printf >>` and `sed -i` did, a new line is appended in place, and a changed one goes to a copy
# beside the file with its owner and mode that replaces it whole: a value that is not UTF-8, a full
# disk or a kill never leaves the file emptied. NEVER THROUGH A LINK (#2190): step 6 writes .env in
# a backend/ the service user owns again, and a link there, or a second name of a root file, had
# root write into the file it named; the file is opened without following one and must have one name.
# So is each folder on the way (#2223): the service user could swap backend/ itself for a link. A
# link in a folder only root can change (/opt on a larger disk) is followed.
env_write() {
  ${SUDO} python3 -I - "$@" <<'PY'
import errno
import os
import re
import stat
import sys

mode, path, key, value = sys.argv[1:5]
if re.search(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]", value):
    sys.exit(f"install: the value for {key} holds a line break or a control character; not written")
try:
    value.encode("utf-8")
except UnicodeEncodeError:
    sys.exit(f"install: the value for {key} is not UTF-8; not written")
if any(ch in value for ch in " #\t\"'"):
    value = '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
parts = os.path.abspath(path).split("/")[1:]
name = parts.pop()
here = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
for depth, part in enumerate(parts, 1):
    folder = "/" + "/".join(parts[:depth])
    above = os.fstat(here)
    roots = above.st_uid == 0 and not above.st_mode & 0o022
    try:
        if not roots and stat.S_ISLNK(os.stat(part, dir_fd=here, follow_symlinks=False).st_mode):
            sys.exit(f"install: {folder} is a symbolic link; nothing was written to {path}. Remove it and re-run the installer.")
        step = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | (0 if roots else os.O_NOFOLLOW), dir_fd=here)
    except OSError as err:
        sys.exit(f"install: {folder} cannot be opened ({err.strerror}); nothing was written to {path}. Re-run the installer.")
    os.close(here)
    here = step
try:
    fd = os.open(name, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=here)
except OSError as err:
    why = "is a symbolic link" if err.errno == errno.ELOOP else f"cannot be opened ({err.strerror})"
    sys.exit(f"install: {path} {why}; nothing was written to it. Remove it and re-run the installer.")
held = os.fstat(fd)
if not stat.S_ISREG(held.st_mode) or held.st_nlink != 1:
    why = "is not a regular file" if not stat.S_ISREG(held.st_mode) else f"is one of {held.st_nlink} hard links to one file"
    sys.exit(f"install: {path} {why}; nothing was written to it. Remove it and re-run the installer.")
with open(fd, encoding="utf-8", closefd=False) as env:
    text = env.read()
lines = text.split("\n")
if lines[-1] == "":
    lines.pop()
looks = re.compile(r"[ \t]*(?:export[ \t]+)?([^=\s#]+)[ \t]*=(.*)")
held_lines = [str(i + 1) for i, line in enumerate(lines) if (m := looks.match(line)) and m.group(1).lower() == key.lower()
              and m.group(2).strip() not in ("", '""', "''")]
if mode == "fill" and held_lines:
    sys.exit(f"install: line {', '.join(held_lines)} of {path} sets {key}, but the app reads no value for it: a later "
             f"line names {key} without '=', or a quote opened above runs over it. Nothing was written and that line "
             "is kept; correct the file and re-run the installer.")
# python-dotenv's parse_binding, step by step (its regexes, its order, its recovery at an error): each
# binding as (key, what follows its `=` on that line or None for a bare key, first line, last line,
# its text, whether the app reads it). Python read the file with universal newlines, so `\n` is every line end, as above.
def parse(src):
    src = src[1:] if src.startswith("﻿") else src
    found_all, pos = [], 0
    while (pos := re.compile(r"\s*").match(src, pos).end()) < len(src):
        start, ok, found, after = pos, True, None, None
        pos = re.compile(r"(?:export[^\S\r\n]+)?").match(src, pos).end()
        if src[pos:pos + 1] != "#":
            m = re.compile(r"'([^']+)'" if src[pos:pos + 1] == "'" else r"([^=\#\s]+)").match(src, pos)
            ok = m is not None
            if ok:
                found, pos = m.group(1), m.end()
        if ok:
            pos = re.compile(r"[^\S\r\n]*").match(src, pos).end()
            if src[pos:pos + 1] == "=":
                sign = re.compile(r"=[^\S\r\n]*").match(src, pos)
                after = src[pos + 1:(src.find("\n", pos) + 1 or len(src) + 1) - 1].strip()
                pos, c = sign.end(), src[sign.end():sign.end() + 1]
                if len(sign.group(0)) > 1 and c == "#":
                    pass  # a space, then `#`: an empty value and a comment
                elif c in ("'", '"'):
                    m = re.compile(r"'((?:\\.|[^'\\])*)'" if c == "'" else r'"((?:\\.|[^"\\])*)"', re.DOTALL).match(src, pos)
                    ok = m is not None
                    pos = m.end() if ok else pos
                elif c not in ("", "\n", "\r"):
                    pos = re.compile(r"[^\r\n]*").match(src, pos).end()
        if ok:
            pos = re.compile(r"(?:[^\S\r\n]*#[^\r\n]*)?").match(src, pos).end()
            m = re.compile(r"[^\S\r\n]*(?:\r\n|\n|\r|$)").match(src, pos)
            ok = m is not None
            pos = m.end() if ok else pos
        if not ok:
            pos = re.compile(r"[^\r\n]*(?:\r|\n|\r\n)?").match(src, pos).end()
            if found is None or after is None:
                continue
        # A line of KEY the app cannot parse (a quote it never closes) is kept, unread, so `set` still
        # replaces it, as it did before this parse; the lines after it were parsed on their own.
        first, last = src.count("\n", 0, start), src.count("\n", 0, pos - 1 if src[pos - 1:pos] == "\n" else pos)
        found_all.append((found, after, first, last, src[start:pos].rstrip(), ok))
    return found_all
# What the app reads, per name in any case: of its spellings the one whose first line comes last, at
# its own last line (env_value's rule).
def reads(found_all):
    spellings, out = {}, {}
    for b in found_all:
        if b[0] is not None and b[5]:
            spellings.setdefault(b[0].lower(), {}).setdefault(b[0], b[2])
            out.setdefault(b[0].lower(), {})[b[0]] = b
    return {k: out[k][max(v.items(), key=lambda item: item[1])[0]] for k, v in spellings.items()}
bindings = parse(text)
mine = [b for b in bindings if b[0] is not None and b[0].lower() == key.lower()]
named = [b for b in mine if b[1] is not None]
if mode == "last" and mine:
    named = [b for b in reads(mine).values() if b[1] is not None]
if not named:
    data = (("\n" if text and not text.endswith("\n") else "") + f"\n{key}={value}\n").encode("utf-8")
    written, whole = f"{key}={value}", text + data.decode("utf-8")
elif mode in ("set", "fill", "last") or (mode == "if-missing" and all(not b[1] for b in named)):
    # `last` keeps the spelling it found, so the line it writes is still the one the app reads.
    # A line the app could not parse is replaced alone: the lines its open quote ran over stay.
    for spelled, _, first, last, _, parsed in reversed(named):
        lines[first:(last if parsed else first) + 1] = [f"{spelled if mode == 'last' else key}={value}"]
    data = ("\n".join(lines) + "\n").encode("utf-8")
    written, whole = f"{named[-1][0] if mode == 'last' else key}={value}", data.decode("utf-8")
else:
    sys.exit(0)
# FAIL CLOSED (#2261): the app must read the line written for KEY, and every other setting it read as
# before (a line an open quote of KEY's hid may come back). A quote KEY's own line left open swallowed
# a line appended after it, and the run said nothing.
before, after_write = reads(bindings), reads(parse(whole))
if (after_write.get(key.lower(), (None,) * 6)[4] != written
        or any(after_write.get(k, (None,) * 6)[4] != b[4] for k, b in before.items() if k != key.lower())):
    sys.exit(f"install: {key} written to {path} would not be what the app reads there, or would change another "
             "setting (a quote left open, or a line the app cannot parse); nothing was written. Correct the file "
             "and re-run the installer.")
new = ""
try:
    if not named:
        with open(fd, "ab", closefd=False) as env:
            env.write(data)
    else:
        temp = f"{name}.{os.urandom(6).hex()}.tmp"
        copy = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=here)
        new = temp
        with os.fdopen(copy, "wb") as out:
            os.fchown(out.fileno(), held.st_uid, held.st_gid)
            os.fchmod(out.fileno(), held.st_mode & 0o7777)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(new, name, src_dir_fd=here, dst_dir_fd=here)
except BaseException as err:
    if new:
        os.unlink(new, dir_fd=here)
    if isinstance(err, OSError):
        sys.exit(f"install: {key} could not be written to {path} ({err.strerror}); the settings there are kept")
    raise
PY
}

set_or_append_env() {
  env_write set "$1" "$2" "$3"
}

# Like set_or_append_env, but ONLY appends when the key is absent — it never overwrites an
# existing value. Used on updates so operator-edited keys (e.g. CORS_ORIGINS) survive.
set_env_if_missing() {
  env_write if-absent "$1" "$2" "$3"
}

# The two above, for backend/.env AFTER the hardening step, which leaves it the service user's
# alone (0600): an installer run by a sudo-capable user reaches it through sudo (#1765). `set`
# replaces a line or appends it, `if-missing` fills only a line that is absent or empty. "Where
# missing" includes a line that is there with nothing on it: .env.example lists keys with no value
# (WEBAUTHN_RP_ID among them), so a fresh install has the line and no value.
env_after_hardening() {
  env_write "$1" "$2" "$3" "$4"
}

run_backend_cmd() {
  local cmd="$1"
  if command -v uv >/dev/null 2>&1; then
    (cd "$BACKEND_DIR" && uv run bash -lc "$cmd")
  elif [[ -x "$BACKEND_DIR/.venv/bin/python" ]]; then
    (cd "$BACKEND_DIR" && source .venv/bin/activate && bash -lc "$cmd")
  else
    echo "Backend virtual environment not ready." >&2
    exit 1
  fi
}

# Guard against wiping real data. A legacy install whose layout predates this script (no
# $INSTALL_DIR/.git) would otherwise hit the `rm -rf "$INSTALL_DIR"` + fresh-clone path below,
# silently destroying the financial database. Refuse loudly if a DB is present; the operator must
# back it up and move it aside (or upgrade in place from an existing .git checkout). Deliberate wipe:
# BALANCE_FORCE_WIPE=1.
refuse_wipe_if_db_present() {
  local dir="$1"
  [[ -d "$dir" ]] || return 0
  local db
  db="$(find "$dir" -maxdepth 4 -name '*.db' -not -path '*/backups/*' -print -quit 2>/dev/null || true)"
  [[ -n "$db" ]] || return 0
  if [[ "${BALANCE_FORCE_WIPE:-}" == "1" ]]; then
    echo "WARNING: BALANCE_FORCE_WIPE=1 — deleting $dir despite the database at $db." >&2
    return 0
  fi
  # The error box reads it (#1894): this run stops BECAUSE there is a database here, so the box
  # must not tell the operator there is none, right above the log line that offers to wipe it.
  WIPE_REFUSED="$db"
  echo "ERROR: refusing to delete $dir — it already holds a database ($db)." >&2
  echo "       This looks like an existing install with real data. Back it up and move it aside," >&2
  echo "       or upgrade in place from an existing $dir/.git checkout, then re-run. To wipe anyway" >&2
  echo "       (DESTROYS the data): re-run with BALANCE_FORCE_WIPE=1." >&2
  exit 1
}

# The database the app reads, as scripts/database_path.sh finds it: DATABASE_URL in backend/.env as
# the app reads it (env_value), else balance.db in BALANCE_DATA_DIR or backend/data (#2262); a
# relative path is the service's, from backend/. Nothing when that line names no SQLite file.
app_database() { # install directory
  local url db=""
  url="$(env_value "$1/backend/.env" DATABASE_URL)"
  case "$url" in
    "") db="${BALANCE_DATA_DIR:-$1/backend/data}/balance.db" ;;
    sqlite*:///*)
      db="${url#*:///}"
      db="${db%%\?*}"
      [[ "$db" == /* ]] || db="$1/backend/$db"
      ;;
  esac
  printf '%s\n' "$db"
}

# Take a consistent snapshot of any DB under $dir before a destructive git op (checkout/reset --hard).
# The DB is normally gitignored so git can't touch it, but a legacy layout may have committed it — and
# a snapshot is a cheap rollback point regardless. Lands in a gitignored dir so reset --hard leaves it.
#
# A COPY SQLITE MAKES, OR NO UPDATE (#1930). VACUUM INTO, through root's own python3 and its sqlite3
# module: it used to need the sqlite3 tool, which the installer does not install, and without it the
# live database was copied with cp, its -wal and -shm beside it, while the service wrote. A copy of
# the database the app reads that fails stops the run here, before the code moves and before the
# migration; it used to say so in passing and migrate all the same. That copy is made first, outside
# backend/data as well; a copy of any other database that fails is a warning. Each copy is named from
# its path under backend/data (a/balance.db as a_balance): two databases of one name in two folders
# had one name for their copies, and VACUUM INTO writes over no file, so every update stopped.
# AS THE OWNER OF backend/ (the second review), whose .env names the database and who can put a file
# in data/, a link at a copy's name or a new venv: as root, a database root's python3 could not copy
# made root run the venv's interpreter, a link had root write through it, and DATABASE_URL could aim
# root at any file. So each copy runs as that user (runuser), the venv's interpreter is the fallback
# only for a user who is not root, and a name already there, a link included, is never opened.
#
# THE SNAPSHOTS ARE PRUNED (#1109). Every run left a full copy of every database behind and nothing
# removed one — 459 MB on the maintainer's box after ONE run over five databases — and a full disk
# breaks the app the snapshot was meant to protect. The newest PRE_UPGRADE_KEEP per database survive,
# this run's own among them, and what left is printed. The loop finds a database anywhere under
# backend/data/ except under backups/, where the snapshots themselves live (#1113).
PRE_UPGRADE_KEEP="${PRE_UPGRADE_KEEP:-5}"
snapshot_db_before_reset() {
  local dir data app app_done="" stamp dest db snap name old py owner as=()
  local copy='import os, sqlite3, sys
os.umask(0o077)
os.close(os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
try:
    c = sqlite3.connect(sys.argv[1]); c.execute("VACUUM INTO ?", (sys.argv[2],)); c.close()
except BaseException:
    os.remove(sys.argv[2]); raise'
  local shape='[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z'
  dir="$(realpath -ms "$1")"
  data="$dir/backend/data"
  owner="$(${SUDO} stat -c %U -- "$dir/backend" 2>/dev/null || echo root)"
  # As that user, its output through root (#2738); as root, root's own command through sudo when
  # this run is not root.
  if [[ "$owner" == "$(${SUDO} id -un)" ]]; then
    [[ -z "$SUDO" ]] || as=("$SUDO")
  else
    as=(owner_output_via_root ${SUDO:+"$SUDO"} setsid -w runuser -u "$owner" --)
  fi
  py=""
  [[ "$owner" == root ]] || py="$dir/backend/.venv/bin/python"
  app="$(app_database "$dir")"
  [[ -z "$app" ]] || app="$(realpath -ms "$app")"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dest="$data/backups/pre-upgrade"
  while IFS= read -r -d '' db; do
    if [[ "$db" == "$app" ]]; then
      [[ -z "$app_done" ]] || continue
      app_done=1
    fi
    name="${db#"$data"/}"
    name="${name#/}"
    name="${name%.db}"
    name="${name//\//_}"
    snap="$dest/${name}_${stamp}.db"
    # A name already there (another database's copy this run, or a link) is never written or removed.
    if ${as[@]+"${as[@]}"} mkdir -p "$dest" </dev/null && { ${as[@]+"${as[@]}"} python3 -I -c "$copy" "$db" "$snap" </dev/null \
        || { [[ -n "$py" ]] && ${SUDO} test -x "$py" && ${as[@]+"${as[@]}"} "$py" -I -c "$copy" "$db" "$snap" </dev/null; }; }; then
      echo "  pre-upgrade DB snapshot: $snap"
    elif [[ "$db" == "$app" ]]; then
      SNAPSHOT_PATH=""
      echo "ERROR: the copy of $db from before this update failed, so nothing was changed." >&2
      echo "       Free space under $dest (or repair its permissions), then run the same command again." >&2
      exit 1
    else
      echo "WARNING: no copy of $db from before this update; the app does not read it, so the update goes on." >&2
      continue
    fi
    # The copy the error box names (#1894): the app's database's, made first, else the first one made.
    [[ -n "${SNAPSHOT_PATH:-}" ]] || SNAPSHOT_PATH="$snap"
    # The stamp sorts, so the name does. The stamp's own shape after `${name}_`, not `${name}_*`:
    # balance_* would count balance_demo's snapshots as balance's and prune the neighbour's.
    while IFS= read -r old; do
      [[ -n "$old" ]] || continue
      ${SUDO} rm -f "$old" "$old-wal" "$old-shm"
      echo "  pre-upgrade DB snapshot pruned: $old"
    done < <(find "$dest" -maxdepth 1 -name "${name}_${shape}.db" -print 2>/dev/null | sort -r | tail -n "+$((PRE_UPGRADE_KEEP + 1))")
  done < <({ ${SUDO} test -f "$app" && printf '%s\0' "$app"; find "$data" -path "$data/backups" -prune -o -name '*.db' -type f -print0; } 2>/dev/null)
}

# THE RELEASE AN INSTALLATION RUNS (#2085; the owner's decision of 5 October 2026: installations
# follow the release tags, each with a dashboard and a landing the release made, so nothing is built
# on the box). Step 3 puts the local `main` on a release's commit, never on a detached tag: the
# backend starts only from a main that origin/main holds (#1362). A repository without a release
# (a fork that never tagged one) is followed on main, as always.
#
# THE UPDATE CHANNEL `main` (#2085: DEV follows main): BALANCE_UPDATE_CHANNEL=main, in this run's
# environment or as backend/.env records it, follows origin/main and builds, as before #2085. Step 5
# records a value given here, where apply_update.sh reads it, as it records BALANCE_PREBUILT_FRONTEND.
follows_main() {
  local channel="${BALANCE_UPDATE_CHANNEL:-}"
  if [[ -z "$channel" ]]; then
    channel="$(env_value "$INSTALL_DIR/backend/.env" BALANCE_UPDATE_CHANNEL)"
  fi
  channel="${channel//[[:space:]\"\']/}"
  [[ "${channel,,}" == main ]]
}

# The newest release tag of the checkout in $1 that origin/main holds (`v0.5.0`; a pre-release such
# as `v0.5.0-rc.1` is never one), or nothing; nothing on the channel `main`. A tag is a release only
# with its notes on main, as apply_update.sh reads them (#2221): a stray tag is passed over. As the
# updater picks it (#2223): newest first, the first whose release attaches this machine's dashboard,
# so not a tag release.yml is still publishing or failed to; the newest only where none does.
# install_target never moves an installation back to an older one.
newest_release_tag() {
  local version noted newest=""
  if follows_main; then
    return 0
  fi
  noted="$(repo_git "$1" ls-tree --name-only origin/main docs/releases/ 2>/dev/null | grep -E '^docs/releases/v[0-9]+\.[0-9]+\.[0-9]+\.md$' || true)"
  while IFS= read -r version; do
    if repo_git "$1" merge-base --is-ancestor "v$version" origin/main 2>/dev/null \
      && { [[ -z "$noted" ]] || grep -qxF "docs/releases/v$version.md" <<<"$noted"; }; then
      newest="${newest:-v$version}"
      if release_published "$version"; then
        printf 'v%s\n' "$version"
        return 0
      fi
    fi
  done < <({ repo_git "$1" tag -l 'v[0-9]*' 2>/dev/null || true; } | sed 's/^v//' \
    | { grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -rV)
  [[ -z "$newest" ]] || printf '%s\n' "$newest"
  return 0
}

# Whether release $1 (`0.5.0`) attaches this machine's dashboard, asked as the bundle helper's
# `--available` asks it for the updater: its checksum is there. Root's own curl, since the helper in
# the installation is the service user's file. No answer without a GitHub origin or a mirror. Its
# limits are the helper's LOOKUP_LIMITS, said there (#2237): a silent GitHub held each tag's ask.
release_published() {
  local slug name limits=(--connect-timeout 10 --max-time 20 --retry 2 --retry-max-time 40)
  slug="$(repo_web_url)"
  slug="${slug#https://github.com/}"
  [[ -n "$slug${BALANCE_RELEASE_DOWNLOADS:-}" ]] || return 1
  case "$(uname -m)" in
    x86_64 | amd64) name="balance-frontend-$1-linux-x64.tar.gz" ;;
    aarch64 | arm64) name="balance-frontend-$1-linux-arm64.tar.gz" ;;
    *) return 1 ;;
  esac
  slug="${BALANCE_RELEASE_DOWNLOADS:-https://github.com/$slug/releases/download}"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "${limits[@]}" -o /dev/null "${slug%/}/v$1/$name.sha256" </dev/null 2>/dev/null
    return
  fi
  # The header asks before step 2 installs curl (#2261): the one-liner's wget then, within the same
  # minute. Without either, no answer.
  command -v wget >/dev/null 2>&1 \
    && timeout 60 wget -q --connect-timeout=10 --read-timeout=20 --tries=3 -O /dev/null "${slug%/}/v$1/$name.sha256" </dev/null 2>/dev/null
}

# Whether step 5 would refuse the bundle BALANCE_PREBUILT_FRONTEND names for who built it (#2261):
# one of this repository's releases, by version or by its URL there, on a box whose GitHub CLI cannot
# check that. The rule of the helper's `--verifiable` (FROM_RELEASES, provenance_checkable), which
# step 1 cannot ask: the helper in an installation is the service user's file, and a new one has none
# yet. backend/tests/test_install_asks_the_named_bundle_first.py holds the two together.
named_bundle_unverifiable() {
  local source="${BALANCE_PREBUILT_FRONTEND:-}" slug="${BALANCE_REPO_SLUG:-meetbalance-app/balance}" url
  # A file there is a tarball to step 5 (it takes its realpath), whatever its name.
  [[ ! -f "$source" ]] || return 1
  case "$source" in
    '') return 1 ;;
    http://* | https://*) url="$source" ;;
    */* | *.tar.gz) return 1 ;;
    *) url="${BALANCE_RELEASE_DOWNLOADS:-https://github.com/$slug/releases/download}"; url="${url%/}/" ;;
  esac
  [[ "$url" == "https://github.com/$slug/releases/download/"* ]] || return 1
  ! { command -v gh >/dev/null 2>&1 && gh attestation --help >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; }
}

# Where step 3 moves an installation that is there already: that release, or origin/main without
# one. NEVER BACK: where the part of main that origin/main holds already holds that release and
# more, because the installation followed main before #2085, it stays on that part until a newer
# release, since its database may carry a migration the release's code cannot start on.
install_target() {
  local tag base
  tag="$(newest_release_tag "$1")"
  if [[ -z "$tag" ]]; then
    echo origin/main
    return 0
  fi
  base="$(repo_git "$1" merge-base main origin/main 2>/dev/null || true)"
  if [[ -n "$base" && "$base" != "$(repo_git "$1" rev-parse "$tag^{commit}")" ]] \
    && repo_git "$1" merge-base --is-ancestor "$tag" "$base" 2>/dev/null; then
    echo "$base"
    return 0
  fi
  echo "$tag"
}

# A new checkout starts on the newest release: its main, put on that release's commit.
to_newest_release() {
  local tag
  tag="$(newest_release_tag "$1")"
  if [[ -n "$tag" && "$(repo_git "$1" rev-parse --abbrev-ref HEAD 2>/dev/null)" == main ]]; then
    repo_git "$1" reset --hard "$tag"
  fi
  return 0
}

# The release HEAD of the checkout in $1 stands on (`v0.5.0`), or nothing: step 5 deploys that
# release's own bundles, which fit no other commit. Nothing on the channel `main`, which builds.
# A tag is a release by newest_release_tag's test (#2237): the service user can tag HEAD, and a
# stray tag sent step 5 for the bundles of a release that does not exist. WHERE ROOT TOOK AN ANCHOR,
# FROM ITS OWN READ (#2261): the service user's local tags could name another release at HEAD, so the
# name is the first of the releases root read (anchor_read's, newest first) whose commit is HEAD.
release_at_head() {
  local version noted
  if follows_main; then
    return 0
  fi
  if [[ -n "${ANCHOR_HEAD:-}" ]]; then
    while read -r version _; do
      [[ "$version" != main ]] || break
      if [[ "$(awk -v name="$version" '$1 == name { print $2 }' "$ANCHOR_DIR/tags")" == "$ANCHOR_HEAD" ]]; then
        printf '%s\n' "$version"
        return 0
      fi
    done <"$ANCHOR_DIR/releases"
    printf '\n'
    return 0
  fi
  noted="$(repo_git "$1" ls-tree --name-only origin/main docs/releases/ 2>/dev/null | grep -E '^docs/releases/v[0-9]+\.[0-9]+\.[0-9]+\.md$' || true)"
  while IFS= read -r version; do
    if repo_git "$1" merge-base --is-ancestor "v$version" origin/main 2>/dev/null \
      && { [[ -z "$noted" ]] || grep -qxF "docs/releases/v$version.md" <<<"$noted"; }; then
      printf 'v%s\n' "$version"
      return 0
    fi
  done < <({ repo_git "$1" tag -l 'v[0-9]*' --points-at HEAD 2>/dev/null || true; } | sed 's/^v//' \
    | { grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -rV)
  printf '\n'
}

# THE LANDING ONLY WHERE IT IS SERVED (#2085): the app serves it with LANDING_PAGE on in
# backend/.env, read as the app reads a yes (1, true, t, yes, y or on, in any case).
landing_page_on() {
  case "$(env_last LANDING_PAGE | tr '[:upper:]' '[:lower:]')" in
    1 | true | t | yes | y | on) return 0 ;;
  esac
  return 1
}

# A landing built with values of its own: its analytics are opt-in at build time
# (landing/src/umami.ts), from a VITE_ variable in this run's environment or in an env file vite
# reads in landing/. The release's landing carries none, so such a box builds its own, as before.
landing_build_values() {
  local file
  if grep -q '^VITE_' <<<"$(compgen -e)"; then
    return 0
  fi
  for file in .env .env.local .env.production .env.production.local; do
    if ${SUDO} grep -qsE '^[[:space:]]*(export[[:space:]]+)?VITE_' "$ROOT_DIR/landing/$file"; then
      return 0
    fi
  done
  return 1
}

# A line on screen under a step (#1894): `warn` (⚠, in yellow), or `plain` (one reassurance, or
# one pointer). The steps call it; the screen draws it (below "The screen and the log").
ui_note() {
  NOTE_STEP+=("$1")
  NOTE_KIND+=("$2")
  NOTE_TEXT+=("$3")
}

# ── The six steps ─────────────────────────────────────────────────────────────
# Each step's body is the code that ran under its `log_step` headings before #1894, in the same
# order; what changed is where its output goes. The memory check moved forward into step 1.

# Step 1: this machine — apt, memory and CPUs, its address, and for an update the fetch that tells
# the header which version it goes to.
step_check() {
log_step "Check this computer"
if ! command -v apt-get >/dev/null 2>&1; then
  echo "This installer currently supports Debian/Ubuntu hosts with apt-get." >&2
  exit 1
fi
# A BUNDLE NAMED FOR THIS RUN THAT STEP 5 WOULD REFUSE, before anything moves (#2261), as
# apply_update.sh asks it (#2237): step 5 met it after the clone.
if named_bundle_unverifiable; then
  echo "ERROR: the release bundle BALANCE_PREBUILT_FRONTEND names goes in only once the GitHub CLI, logged in," >&2
  echo "       checks who built it, and this run would have refused it in step 5. Log it in as '$(id -un)'" >&2
  echo "       (gh auth login) and run the installer again, or run it without BALANCE_PREBUILT_FRONTEND." >&2
  exit 1
fi
# HARD LINKS STAY THEIR OWNER'S (#2190). This run and its hardening step chown the tree as root, and a
# chown changes a file under every name it has: with fs.protected_hardlinks off, the service user may
# give any root file a name in its tree, and the next chown hands that file to it. Before the
# header's chown of .git below.
hardlinks="$(cat "$PROTECTED_HARDLINKS" 2>/dev/null || true)"
if [[ "$hardlinks" != 1 ]]; then
  [[ -n "$hardlinks" ]] && hardlinks="is $hardlinks" || hardlinks="could not be read"
  echo "fs.protected_hardlinks $hardlinks on this computer: the service user could" >&2
  echo "give a root file a second name in its folders, and this installer's chown would hand that file" >&2
  echo "to it. Turn the protection on (sudo sysctl -w fs.protected_hardlinks=1, and a line" >&2
  echo "fs.protected_hardlinks = 1 in /etc/sysctl.d/ to keep it) and run the installer again." >&2
  exit 1
fi
HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"

# THE MINIMUM IS 3 GB of RAM, measured 17 September 2026 on a real 2 GB Debian VPS: a cold
# build passed 7 of 10 there even with the two build-time switches that took it from 0 of 3, and
# 70 % is not a minimum anyone should be given.
#
# The threshold below is 2800 MB of RAM+swap rather than 3072, because this check has one job:
# warn a box that will fail without warning a box that will not. A machine sold as 3 GB commonly
# reports slightly under 3072 once the hypervisor and firmware have taken their slice, and a
# threshold that fires on the recommended configuration is a threshold people learn to ignore.
# 2800 is 3072 minus the 271 MB run-to-run spread: below any plausible 3 GB reading, comfortably
# above 2.5 GB. It was 2048 before -- the exact total measured to FAIL.
log_step "Check available memory"
# procps (`free`) comes with the OS packages of step 2; before that, the kernel's own figures are
# the same numbers.
if command -v free >/dev/null 2>&1; then
  mem_total_mb="$(free -m 2>/dev/null | awk '/^Mem:/{print $2}')"
  swap_total_mb="$(free -m 2>/dev/null | awk '/^Swap:/{print $2}')"
else
  mem_total_mb="$(awk '/^MemTotal:/{print int($2 / 1024)}' /proc/meminfo 2>/dev/null || true)"
  swap_total_mb="$(awk '/^SwapTotal:/{print int($2 / 1024)}' /proc/meminfo 2>/dev/null || true)"
fi
usable_mb=$(( ${mem_total_mb:-0} + ${swap_total_mb:-0} ))
echo "  CPUs: $(nproc), RAM: ${mem_total_mb:-?}MB  —  3GB RAM and 2 CPUs recommended"
if [ "${usable_mb:-0}" -lt 2800 ]; then
  echo "  ⚠  This machine has ${mem_total_mb:-?}MB of RAM. Balance needs 3GB to build the"
  echo "      dashboard; below that the build is OOM-killed. If you cannot give it more memory,"
  echo "      swap will get the build through — slowly — e.g.:"
  echo "        sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile \\"
  echo "          && sudo mkswap /swapfile && sudo swapon /swapfile \\"
  echo "          && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab"
  echo "      then re-run this installer."
  ui_note 1 warn "$(awk -v mb="$usable_mb" -v swap="${swap_total_mb:-0}" 'BEGIN { printf "%.1f GB of memory%s", mb / 1024, (swap > 0 ? " and swap" : "") }'). Building the dashboard needs about 3 GB."
fi

FRONTEND_HOST="${BALANCE_FRONTEND_HOST:-$(resolve_frontend_host || true)}"
if [[ -z "$FRONTEND_HOST" ]]; then
  echo "Unable to determine a non-localhost frontend host. Set BALANCE_FRONTEND_HOST explicitly." >&2
  exit 1
fi

# Before the first read of the service user's .git (#2261): what would hold root's git up there, or
# that user's, stops the run here, with its name, rather than leaving it waiting.
if id -u balance >/dev/null 2>&1 && { ${SUDO} test -e "$INSTALL_DIR/.git" || ${SUDO} test -L "$INSTALL_DIR/.git"; } \
  && odd="$(git_dir_odd "$INSTALL_DIR")"; then
  echo "ERROR: $odd. git, root's or the service user's, would wait on it or read past the repository," >&2
  echo "       and no clone this installer makes holds it: remove it and run the installer again." >&2
  exit 1
fi
# Before the first fetch, the header's below: the repository this run fetches from.
repo_url_from_existing_origin
git_credential_open
if [[ "$IS_UPDATE" == true ]]; then
  versions_for_update
else
  versions_for_install
fi
if [[ "$IS_UPDATE" == true && -n "$TO_VERSION" ]]; then
  STEP_NAME[3]="Downloading Balance $TO_VERSION"
elif [[ -n "$NEWEST_RELEASE" ]]; then
  STEP_NAME[3]="Downloading Balance $NEWEST_RELEASE"
fi
}

# Step 2: the tools — OS packages, Node.js, uv.
step_tools() {
log_step "Install OS packages"
apt_get update
apt_get install -y --no-install-recommends \
  git curl ca-certificates openssl gnupg build-essential python3 python3-venv python3-pip \
  tesseract-ocr poppler-utils sudo procps psmisc qrencode
# psmisc is fuser, which balance-frontend.service runs before it starts to free the demo's port.
# qrencode draws the QR code of the dashboard's address in the closing box (#1894).

log_step "Check required tooling"
ensure_cmd git "Install git: sudo apt-get install -y git"

# Install Node.js if it is missing or below the floor. On a box that already runs an older major
# this is also the UPGRADE path: the block rewrites /etc/apt/sources.list.d/nodesource.sources to
# the new major line, and the apt-get install that follows moves the box onto it. Re-running the
# installer is therefore how an existing box gets a new Node major; nothing else in this repo does
# it, and `apply_update.sh` never touches Node.
# NOTHING DOWNLOADED IS RUN (#1756). This used to pipe NodeSource's setup script into bash; the
# block writes the apt source, keyring and `nodejs` preference that script wrote, and trusts the
# signing key only when its fingerprint is the one below, so apt checks every package against it.
# ONLY THAT KEY (#1930): the file is imported into a keyring home of its own, the pinned key alone is
# exported from there, and that export must hold one primary key with the full pinned fingerprint.
# The file used to reach apt's keyring whole once its first key matched, a second key in it as well.
NODESOURCE_FINGERPRINT=6F71F525282841EEDAF851B42F59B5F99B1BE0B4
if ! command -v node >/dev/null 2>&1 || node_below_floor; then
  log_step "Install Node.js ${NODE_FLOOR_MAJOR}.x"
  NODE_ARCH="$(dpkg --print-architecture)"
  if [[ "$NODE_ARCH" != amd64 && "$NODE_ARCH" != arm64 ]]; then
    echo "NodeSource builds Node.js for amd64 and arm64 only; this box is $NODE_ARCH." >&2
    exit 1
  fi
  NODE_KEY="$(mktemp)"
  NODE_GNUPGHOME="$(mktemp -d)"
  curl -fsSL -o "$NODE_KEY" "https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key"
  gpg --homedir "$NODE_GNUPGHOME" --batch --no-autostart --quiet --import "$NODE_KEY" 2>/dev/null || true
  gpg --homedir "$NODE_GNUPGHOME" --batch --no-autostart --export "$NODESOURCE_FINGERPRINT" > "$NODE_KEY" 2>/dev/null || true
  if [[ "$(gpg --homedir "$NODE_GNUPGHOME" --batch --no-autostart --show-keys --with-colons "$NODE_KEY" 2>/dev/null \
          | awk -F: '$1 == "pub" {n++; p = 1; next} p && $1 == "fpr" {f = $10; p = 0} END {if (n == 1) print f}')" \
        != "$NODESOURCE_FINGERPRINT" ]]; then
    echo "NodeSource's signing key is not the one install.sh pins ($NODESOURCE_FINGERPRINT); refusing it." >&2
    rm -rf "$NODE_KEY" "$NODE_GNUPGHOME"
    exit 1
  fi
  ${SUDO} mkdir -p /usr/share/keyrings
  ${SUDO} tee /usr/share/keyrings/nodesource.gpg < "$NODE_KEY" > /dev/null
  ${SUDO} chmod 644 /usr/share/keyrings/nodesource.gpg
  rm -rf "$NODE_KEY" "$NODE_GNUPGHOME"
  ${SUDO} rm -f /etc/apt/sources.list.d/nodesource.list
  ${SUDO} tee /etc/apt/sources.list.d/nodesource.sources > /dev/null <<NODESOURCE
Types: deb
URIs: https://deb.nodesource.com/node_${NODE_FLOOR_MAJOR}.x
Suites: nodistro
Components: main
Architectures: ${NODE_ARCH}
Signed-By: /usr/share/keyrings/nodesource.gpg
NODESOURCE
  printf 'Package: nodejs\nPin: origin deb.nodesource.com\nPin-Priority: 600\n' \
    | ${SUDO} tee /etc/apt/preferences.d/nodejs > /dev/null
  apt_get update
  apt_get install -y --no-install-recommends nodejs
fi

if node_below_floor; then
  echo "Node.js ${NODE_FLOOR_MAJOR}.${NODE_FLOOR_MINOR}+ is required. Current: $(node -v)" >&2
  exit 1
fi

ensure_cmd node "Install Node.js ${NODE_FLOOR_MAJOR}.${NODE_FLOOR_MINOR}+"
ensure_cmd npm "Install npm"

# UV AT THE VERSION CI PINS (#1366). Every workflow runs `pip install uv==` this version, and
# `scripts/check_workflow_hardening.py` holds the line below equal to them. A missing uv, or one on
# another version, is replaced by Astral's release archive of exactly this version, so a self-hoster
# runs the uv CI tested rather than whatever Astral published last. The PATH is widened first:
# sudo's has no ~/.local/bin, and a check on it would pass a pinned /usr/local/bin/uv while another
# uv in ~/.local/bin is the one the steps below run and copy over it.
# THE ARCHIVE IS CHECKED BEFORE IT IS UNPACKED (#1756). Its sha256 per architecture is pinned below,
# copied from the `.sha256` file beside each archive on the GitHub release of UV_VERSION;
# apply_update.sh reads these lines too, and a version bump changes all three together. This used
# to pipe Astral's installer script into sh, which ran whatever that URL served on the day.
UV_VERSION=0.13.4
UV_SHA256_X86_64=2b428396f12572d4429cf210ca234dd599a33b3af0958a4d5ed569d63e3f344f
UV_SHA256_AARCH64=1ae72b4718729e2ccc4f1ae2c6d1e531ca8467800e0546e9130b3886023a60ab
installed_uv_version() { uv --version | awk '{print $2}'; }

export PATH="$HOME/.local/bin:/root/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1 || [[ "$(installed_uv_version)" != "$UV_VERSION" ]]; then
  log_step "Install uv ${UV_VERSION}"
  case "$(uname -m)" in
    x86_64) UV_TRIPLE=x86_64-unknown-linux-gnu; UV_SHA256="$UV_SHA256_X86_64" ;;
    aarch64 | arm64) UV_TRIPLE=aarch64-unknown-linux-gnu; UV_SHA256="$UV_SHA256_AARCH64" ;;
    *) echo "install.sh pins uv for x86_64 and aarch64 only; this box is $(uname -m)." >&2; exit 1 ;;
  esac
  UV_TMP="$(mktemp -d)"
  curl -fLsS -o "$UV_TMP/uv.tar.gz" \
    "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${UV_TRIPLE}.tar.gz"
  if ! echo "${UV_SHA256}  $UV_TMP/uv.tar.gz" | sha256sum --check --status; then
    echo "The uv ${UV_VERSION} archive does not have the sha256 install.sh pins; refusing it." >&2
    rm -rf "$UV_TMP"
    exit 1
  fi
  tar -xzf "$UV_TMP/uv.tar.gz" -C "$UV_TMP"
  mkdir -p "$HOME/.local/bin"
  install -m 0755 "$UV_TMP/uv-${UV_TRIPLE}/uv" "$UV_TMP/uv-${UV_TRIPLE}/uvx" "$HOME/.local/bin/"
  rm -rf "$UV_TMP"
fi

ensure_cmd uv "Install uv from https://github.com/astral-sh/uv/releases"
# The archive is unpacked into ~/.local/bin, first on the PATH above. A uv found before it would be
# the one the copy to /usr/local/bin below hands to the services.
if [[ "$(installed_uv_version)" != "$UV_VERSION" ]]; then
  echo "uv ${UV_VERSION} is required. Current: $(uv --version) at $(command -v uv)" >&2
  exit 1
fi

log_step "Ensure system-wide service runtime tools"
# Install uv to a system location the non-root service user can reach. The services no longer
# run as root, so a /root/.local copy would be unreadable to them under ProtectHome.
UV_BIN="$(command -v uv)"
if [[ "$UV_BIN" != "/usr/local/bin/uv" ]]; then
  ${SUDO} install -m 0755 "$UV_BIN" /usr/local/bin/uv
fi
}

# THE CHECKS THAT ALERT PAUSE WITH BALANCE (#2190). While a run has the services stopped, the health
# check and the weekly restore drill found Balance down and failed: a false alarm on every
# update. Each one that runs stops with the services, and the run starts them again at its end
# (on_exit), a failed run too, when Balance may really be down.
pause_alert_timers() {
  local timer
  for timer in balance-health.timer balance-backup-verify.timer; do
    if ${SUDO} systemctl is-active --quiet "$timer" 2>/dev/null && ${SUDO} systemctl stop "$timer"; then
      ALERT_TIMERS+=("$timer")
    fi
  done
}

# Step 3: the code — the copy of the database first, then a clone, or a fetch and a reset.
step_download() {
log_step "Prepare /opt/balance"
${SUDO} mkdir -p /opt
# THE SYSTEM-WIDE ENTRY GOES (#2220). An install before #2190, and apply_update.sh run as root until
# #2220, added the installation to git's system-wide safe.directory, which switched git's ownership
# guard off for root against a repository the service user controls.
${SUDO} git config --system --unset-all safe.directory "^${INSTALL_DIR}\$" 2>/dev/null || true
# ROOT'S ANCHOR, FIRST HALF (#2220, above `anchor_read`): where main is, read by root before the
# service user's git fetches anything, so a run that cannot read it leaves the tree as it was.
if [[ -d "$INSTALL_DIR/.git" ]] && id -u balance >/dev/null 2>&1 && ! anchor_remote_tip; then
  exit 1
fi
# Set before the block so the closing message can read it under `set -u` on every path.
NOT_UPDATED=""
# The git below runs as the service user once it exists (repo_git, #2190), so root no longer marks
# the installation a safe.directory for every user, which switched git's own guard off for root.
[[ ! -d "$INSTALL_DIR/.git" ]] || repo_back_to_the_service_user
if [[ "$ROOT_DIR" != "$INSTALL_DIR" ]]; then
  if [[ -d "$INSTALL_DIR/.git" ]]; then
    echo "Existing git repo found in $INSTALL_DIR; updating it to the newest release"
    # Snapshot any DB before the git ops below: `git checkout main` / `reset --hard`
    # would delete a DB a legacy layout had committed (on new main it is gitignored/absent).
    snapshot_db_before_reset "$INSTALL_DIR"
    # Fetch with the token-injected URL when installing from a private fork, then scrub the
    # token back out so it is never persisted in .git/config — keeping the repository.
    repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL"
    repo_git "$INSTALL_DIR" "${GIT_CRED[@]}" fetch origin --prune
    repo_git "$INSTALL_DIR" checkout main
    target="$(install_target "$INSTALL_DIR")"
    repo_git "$INSTALL_DIR" reset --hard "$target"
    repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL_PERSISTED"
  elif [[ -d "$ROOT_DIR/.git" ]]; then
    echo "Cloning from local checkout into $INSTALL_DIR"
    refuse_wipe_if_db_present "$INSTALL_DIR"
    ${SUDO} rm -rf "$INSTALL_DIR"
    ${SUDO} git clone "$ROOT_DIR" "$INSTALL_DIR"
    # The clone's origin must not be the directory the operator stood in: point it at where
    # that checkout came from (its own origin, minus any credential), or at REPO_URL when it
    # has none.
    LOCAL_ORIGIN="$(git -C "$ROOT_DIR" remote get-url origin 2>/dev/null || true)"
    ${SUDO} git -C "$INSTALL_DIR" remote set-url origin "$(strip_url_credentials "${LOCAL_ORIGIN:-$REPO_URL}")"
    # Root's own clone anchors what the service user's reset below may move it to (#2220).
    ANCHOR_TIPS="$(${SUDO} git -C "$INSTALL_DIR" rev-parse HEAD) $(${SUDO} git -C "$INSTALL_DIR" for-each-ref --format='%(objectname)' refs/remotes/origin/main)"
    repo_back_to_the_service_user
    to_newest_release "$INSTALL_DIR"
  else
    echo "No git metadata found in current directory; cloning from fixed repository URL"
    refuse_wipe_if_db_present "$INSTALL_DIR"
    ${SUDO} rm -rf "$INSTALL_DIR"
    ${SUDO} git "${GIT_CRED[@]}" clone "$REPO_URL" "$INSTALL_DIR"
    # Don't leave the token in the cloned repo's config — and keep the repository.
    ${SUDO} git -C "$INSTALL_DIR" remote set-url origin "$REPO_URL_PERSISTED"
    ANCHOR_TIPS="$(${SUDO} git -C "$INSTALL_DIR" rev-parse HEAD) $(${SUDO} git -C "$INSTALL_DIR" for-each-ref --format='%(objectname)' refs/remotes/origin/main)"
    repo_back_to_the_service_user
    to_newest_release "$INSTALL_DIR"
  fi
else
  # RUN FROM INSIDE ITS OWN INSTALL (ROOT_DIR == INSTALL_DIR). Measured 5 September 2026 on the
  # website host: `bash install.sh <token>` run twice from /opt/balance rebuilt the code already
  # there and fetched nothing — FETCH_HEAD was a day old — and said nothing about it, so the site
  # kept serving the previous installer for a morning. The docs described the skip; the run did
  # not. On a clean `main` this is an update and does what the piped path does. With an untracked
  # file on a path the update writes, it does not touch git: it says so here, builds what is there,
  # and says so again at the end — never a silent skip. Wherever the backend unit would not start
  # — a named branch other than main, a detached HEAD, a main with changes to tracked files — it
  # stops here instead (#1362): see the refusal below.
  if [[ -d "$INSTALL_DIR/.git" ]]; then
    # What git (or repo_git's own check) said when it could not read the branch goes into the
    # refusal (#3026): "on branch '?'" alone sent its reader looking for a branch. One line, every
    # URL credential and control byte taken out, since the service user wrote what it may quote.
    branch_err="$(mktemp)"
    branch="$(repo_git "$INSTALL_DIR" rev-parse --abbrev-ref HEAD 2>"$branch_err" || echo '?')"
    # The bytes first: a control byte between a credential and its `@` would hide it from the strip.
    branch_why="$(LC_ALL=C tr -cd '\11\12\40-\176' <"$branch_err" | strip_url_credentials | sed 's/^ERROR: //' | paste -sd ' ' - | cut -c1-400)"
    rm -f "$branch_err"
    # Only changed or staged TRACKED files block an update (#1148): `reset --hard` leaves
    # untracked files alone, so a stray note or download cannot be lost by it — measured
    # 14 September 2026 on the website host, where one untracked file that belonged to nothing
    # kept the site on the old code. The one untracked file that CAN be lost — one on a path the
    # commit the reset goes to tracks, which it would overwrite without a word — is checked after
    # the fetch, by name.
    if [[ "$branch" == "?" ]]; then
      NOT_UPDATED="git could not read the branch in $INSTALL_DIR: ${branch_why:-git gave no reason}"
    elif [[ "$branch" == "HEAD" ]]; then
      NOT_UPDATED="on a detached HEAD, not main"
    elif [[ "$branch" != "main" ]]; then
      NOT_UPDATED="on branch '$branch', not main"
    elif ! changes="$(repo_git "$INSTALL_DIR" status --porcelain --untracked-files=no 2>/dev/null)"; then
      # A status that failed or overran its bound (#2731) is no clean tree.
      NOT_UPDATED="local changes unknown: git status in $INSTALL_DIR gave no answer"
    elif [[ -n "$changes" ]]; then
      NOT_UPDATED="local changes in $INSTALL_DIR"
    else
      echo "Running from inside $INSTALL_DIR on a clean main; updating it to the newest release"
      snapshot_db_before_reset "$INSTALL_DIR"
      repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL"
      repo_git "$INSTALL_DIR" "${GIT_CRED[@]}" fetch origin --prune
      target="$(install_target "$INSTALL_DIR")"
      untracked="$(repo_git "$INSTALL_DIR" ls-files --others --exclude-standard)"
      collision="$(comm -12 <(printf '%s\n' "$untracked" | LC_ALL=C sort) <(repo_git "$INSTALL_DIR" ls-tree -r "$target" --name-only | LC_ALL=C sort))"
      if [[ -n "$collision" ]]; then
        NOT_UPDATED="untracked file(s) on a path the update writes: $(paste -sd ' ' <<<"$collision")"
      else
        if [[ -n "$untracked" ]]; then
          echo "    Untracked file(s) left alone — an update does not touch them: $(paste -sd ' ' <<<"$untracked")"
        fi
        repo_git "$INSTALL_DIR" reset --hard "$target"
      fi
      repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL_PERSISTED"
    fi
    if [[ -n "$NOT_UPDATED" && "$branch" != "?" && ( "$branch" != "main" || "$NOT_UPDATED" == "local changes"* ) ]]; then
      # REFUSED HERE, BEFORE ANYTHING IS BUILT OR MIGRATED (#1362). The backend unit starts only from
      # a clean main (scripts.check_live_branch, the owner's decisions of 24 and 27 September 2026):
      # not from a named branch other than main, a detached HEAD, or a main with changes to tracked
      # files. The migration step below would first move the database to what this tree holds, a
      # schema main may never carry, and the restart would then refuse anyway. So the run stops at
      # its start and leaves the tree, the build and the database as they were. An untracked file
      # does not brake the unit, so that case is still built (below). The git it names runs as the
      # tree's owner: root's own refuses the service user's tree as of dubious ownership (#2223).
      hint_git=git
      if id -u balance >/dev/null 2>&1; then
        hint_git="sudo setsid -w runuser -u balance -- git"
      fi
      echo "⚠  NOT UPDATING ($NOT_UPDATED), and not installing either: this run stops here (#1362)." >&2
      if [[ "$branch" == "main" ]]; then
        echo "    It would migrate the database to a state no commit records, and the backend service" >&2
        echo "    does not start from a main with uncommitted changes. Commit or discard them" >&2
        echo "    ($hint_git -C $INSTALL_DIR status) and run it again; develop in a clone of its own." >&2
        echo "    The one-liner (wget -qO- https://meetbalance.app/install.sh | bash) is not a way" >&2
        echo "    around this: it resets main unconditionally and would discard them." >&2
      else
        echo "    It would migrate the database to this tree's schema, and the backend service starts" >&2
        echo "    only from main. Put the tree back on main ($hint_git -C $INSTALL_DIR switch main) and run" >&2
        echo "    it again; develop in a clone of its own." >&2
      fi
      exit 1
    fi
    # NOR WHERE THE SERVICE USER EXISTS (#2190). The code already here is then that user's to commit
    # or change, and steps 4 to 6 would build and run it as root.
    if [[ -n "$NOT_UPDATED" ]] && id -u balance >/dev/null 2>&1; then
      echo "⚠  NOT UPDATING ($NOT_UPDATED), and not installing either: this run stops here (#2190)." >&2
      echo "    The code in $INSTALL_DIR is the service user's to change, and this run would build and" >&2
      echo "    run it as root. Move that file away (or put the tree back on a clean main) and run it again." >&2
      exit 1
    fi
    if [[ -n "$NOT_UPDATED" ]]; then
      echo "⚠  NOT UPDATING ($NOT_UPDATED): building the code that is already in $INSTALL_DIR." >&2
      echo "    To update, commit or stash those changes (or move that file) and re-run." >&2
      echo "    The one-liner (wget -qO- https://meetbalance.app/install.sh | bash) is not a way" >&2
      echo "    around this: it resets main unconditionally and would discard them." >&2
    fi
  fi
fi

# ROOT'S ANCHOR (#2220, above `anchor_read`), read while the repository is still the service user's,
# and before Balance stops: a run refused here leaves it running. A first install has no such user,
# and root's git did everything above.
if id -u balance >/dev/null 2>&1 && ! anchor_read; then
  exit 1
fi

# Read before the chown below, while the repository is still its git's user's own: git took
# `-c safe.directory` (repo_git) only from 2.38 on, and on Ubuntu 22.04's 2.34 a read of a tree root
# owns came back empty, so every update closed "repaired" instead of naming its new version (#2190).
INSTALLED_VERSION="$(balance_version "$INSTALL_DIR")"
STEP_NAME[3]="Downloading Balance${INSTALLED_VERSION:+ $INSTALLED_VERSION}"
# The release this tree is (#2085): step 5 takes that release's own bundles, and on any other
# commit builds as before. Read here for the same reason as the version above.
RELEASE_TAG="$(release_at_head "$INSTALL_DIR")"
newest_tag="$(newest_release_tag "$INSTALL_DIR")"
# THE COMMIT THE LANDING'S PAGES NAME (#2284), passed to its build: step 5 builds it as the service
# user in a tree root owns, where that user's git refuses ("dubious ownership"), and no safe.directory
# is added for it (#2220). With an anchor it is the commit root hashed and compares the tree with;
# without one there is no service user yet, and root's own git reads it.
LANDING_COMMIT="${ANCHOR_HEAD:-}"
if [[ -z "$LANDING_COMMIT" ]] && ! id -u balance >/dev/null 2>&1; then
  LANDING_COMMIT="$(repo_git "$INSTALL_DIR" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null || true)"
fi
past_newest=""
if [[ -z "$RELEASE_TAG" && -n "$newest_tag" ]] \
  && repo_git "$INSTALL_DIR" merge-base --is-ancestor "$newest_tag" HEAD 2>/dev/null; then
  past_newest=1
fi

# BALANCE STOPS BEFORE THE TREE CHANGES HANDS (#2189). From the chown below to step 6's restart the
# tree is this run's owner's, but for what step 4 lends the service user, and step 4 moves the
# database to the new schema. The old backend ran through all of it: on the development box on
# 6 October 2026, two minutes of its scheduled jobs failing on `Permission denied` (the sync on the
# Enable Banking key, the places, the OCR backfill) and 500s on the API. Step 6's restart starts it
# again. Here, after the refusals above, so a run that stops there leaves Balance running.
if [[ "$IS_UPDATE" == true ]]; then
  log_step "Stop Balance while its files change hands and its database moves"
  pause_alert_timers
  if ${SUDO} systemctl stop balance-frontend.service balance.service; then
    SERVICES_STOPPED=1
  fi
fi
end_service_user_processes
${SUDO} chown -R "$INSTALL_OWNER":"$INSTALL_GROUP" "$INSTALL_DIR"
# The chown keeps a mode, and git tracks no folder's: one the service user opened to everyone (0777)
# let a process of that user's replace a script in it before root runs it (#2190).
${SUDO} chmod -R go-w "$INSTALL_DIR"
# Only now, with no process of the service user's left and the tree root's, is it compared (#2220).
if [[ -n "${ANCHOR_TREE:-}" ]]; then
  refusal="$(anchor_tree_refusal)"
  if [[ -n "$refusal" ]]; then
    echo "ERROR: $refusal: the service user's git configuration or one of its processes changed it." >&2
    echo "       This run builds nothing, and Balance stays stopped. Look at $INSTALL_DIR/.git/config and its hooks," >&2
    echo "       remove what is not yours, and run the installer again." >&2
    exit 1
  fi
fi
ROOT_DIR="$INSTALL_DIR"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
if [[ "$IS_UPDATE" == true && -n "$SNAPSHOT_PATH" ]]; then
  ui_note 3 plain "A copy of your data was made first (backups/pre-upgrade)."
fi
if [[ -n "$NOT_UPDATED" ]]; then
  ui_note 3 warn "Not updated ($NOT_UPDATED): the code already here is built."
elif [[ -n "$past_newest" ]]; then
  ui_note 3 plain "Newer than the newest release (${newest_tag#v}): this code stays, and is built here, until a newer one."
fi
}

# The backend's Python, from backend/: as the service user once step 4 has given that user what
# that Python writes (BACKEND_AS, #2162), else as this run's user. As the service user its output goes
# through root (owner_output_via_root, #2744), shown after it ends; a file root cannot make runs no
# command. backend_build, for `uv sync` alone, keeps root's terminal for its live output.
backend_run() {
  if [[ -n "${BACKEND_AS[*]+set}" ]]; then
    owner_output_via_root backend_build "$@"
  else
    backend_build "$@"
  fi
}

backend_build() {
  (cd "$BACKEND_DIR" && ${BACKEND_AS[@]+"${BACKEND_AS[@]}"} "$@" </dev/null)
}

# NO COPY OF .env THROUGH A LINK (#2093). Root runs step 4 in a tree the service user could write
# until the chown of step 3, which leaves a link a link, pointing where it did. A link at the ring
# had root copy every key into, and prune in, a folder that user chose; one inside it had cp write
# through it; and the hardening step chmods the ring, through such a link too. Checked before the
# step writes, with the tests `_refusal` in scripts/_env_sidecars.py gives its Python writers: no
# link at backend/, .env or the ring, neither folder writable by group or others (the chown keeps a
# mode the service user set, and whoever may write either can put the link down after this check),
# a ring of backend/'s owner or of this run's user, and no link in it. A link at .env (#2162) had cp
# copy the file it named into the ring, and the writers write through it. Prints why, or nothing;
# checked again once the service user has given back what it held for the step's Python (#2162).
env_ring_refusal() {
  local ring="$BACKEND_DIR/.env-backups"
  if [[ -L "$BACKEND_DIR" ]]; then
    echo "$BACKEND_DIR is a symbolic link"
  elif [[ -L "$BACKEND_DIR/.env" ]]; then
    echo "$BACKEND_DIR/.env is a symbolic link"
  elif [[ -L "$ring" ]]; then
    echo "$ring is a symbolic link"
  elif [[ -n "$(find "$BACKEND_DIR" -maxdepth 0 -perm /022 -print -quit)" ]]; then
    echo "$BACKEND_DIR can be written by other users than its owner (chmod go-w)"
  elif [[ -e "$ring" && "$(stat -c %u "$ring")" != "$(stat -c %u "$BACKEND_DIR")" \
    && "$(stat -c %u "$ring")" != "$(id -u)" ]]; then
    echo "$ring belongs to another user"
  elif [[ -e "$ring" && -n "$(find "$ring" -maxdepth 0 -perm /022 -print -quit)" ]]; then
    echo "$ring can be written by other users than its owner (chmod go-w)"
  elif [[ -e "$ring" && -n "$(find "$ring" -mindepth 1 -maxdepth 1 -type l -print -quit)" ]]; then
    echo "$ring holds a symbolic link"
  fi
}

# WHAT STEP 4 GIVES THE SERVICE USER (#2162): what the backend's Python writes, and backend/ itself,
# where the key heal replaces .env through a file beside it and the pruner removes the copies made
# there before #1115. Nothing else in backend/ becomes that user's: the code root runs and installs
# in steps 5 and 6 (backend/scripts, backend/balance.service) stays in folders it cannot write.
BACKEND_HELD=(.env .env-backups data .venv .uv-cache .uv-python .env.rotate-tmp)

# The rest of backend/'s top, one line per entry: its inode, owner and change time, sorted. Owning
# backend/, the service user can move, replace or add an entry there, never give one back its inode
# and change time; the same lines after its turn mean it did none of that. Its copies of .env beside
# the file are the pruner's to remove.
backend_top() {
  local skip=() name
  for name in "${BACKEND_HELD[@]}" '.env.bak-*' '.env.bak.*' '.env.newkey.*'; do
    skip+=(! -name "$name")
  done
  find "$BACKEND_DIR" -mindepth 1 -maxdepth 1 "${skip[@]}" -printf '%i %U %C@ %P\n' | LC_ALL=C sort
}

# Step 4: the database — the backend's packages, backend/.env, the migrations.
step_database() {
refusal="$(env_ring_refusal)"
if [[ -n "$refusal" ]]; then
  echo "ERROR: refusing to keep copies of .env: $refusal. Nothing was written." >&2
  echo "       Only the install's owner should be able to put that there: remove it (or give the" >&2
  echo "       folder back) and re-run install.sh." >&2
  exit 1
fi

if [[ ! -f "$BACKEND_DIR/.env" ]]; then
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
  env_was_fresh=true
  # The ring exists before the unit starts (#1115): the hardened unit lists `.env-backups` in
  # `ReadWritePaths`, and systemd refuses to start a service over a path that is not there. The
  # existing-.env branch below creates it when it writes its copy; a fresh install has no copy to
  # write and used to start without the directory — and therefore not at all.
  mkdir -p "$BACKEND_DIR/.env-backups"
else
  env_was_fresh=false
  # Back up an existing operator .env ONCE before we touch it, so a bad write here is always
  # recoverable. Into the ring beside the file (#1115): `backend/.env-backups/` holds every copy
  # of the secrets — the app's, the heal's, the rotation's and this one — outside `data/`, so a
  # copy of the data is not a copy of the keys. Gitignored as a directory.
  mkdir -p "$BACKEND_DIR/.env-backups"
  cp "$BACKEND_DIR/.env" "$BACKEND_DIR/.env-backups/.env.bak.$(date -u +%Y%m%dT%H%M%SZ)"
  # A ring of two, not a heap (#1115): every copy carries SECRET_KEY, API_TOKEN, the VAPID key
  # and the app-id in clear text, and an install that has been updated a dozen times held the
  # key in a dozen files. The stamp sorts, so the name does; the copy just made is the newest.
  # The same rule the Python writers apply through scripts/_env_sidecars.py. Copies made beside
  # the file before the move are that pruner's, on the next heal or rotation.
  while IFS= read -r old_env_backup; do
    [[ -n "$old_env_backup" ]] || continue
    rm -f "$old_env_backup" && echo "  pruned an older .env backup: $(basename "$old_env_backup")"
  done < <(find "$BACKEND_DIR/.env-backups" -maxdepth 1 -name '.env.bak.*' -print 2>/dev/null | sort -r | tail -n +3)
fi

# A key or a token is missing only where the app reads none (#2221): a new key written after an
# `export SECRET_KEY=` line was the one the app read, and no secret encrypted under the old opened.
# `fill` stops where a line still holds a value the app cannot read, never overwriting it (#2238).
if [[ -z "$(env_last SECRET_KEY)" ]]; then
  env_write fill "$BACKEND_DIR/.env" "SECRET_KEY" "$(generate_secret)"
fi

# ENVIRONMENT / LOG_FORMAT / CORS_ORIGINS: force the host-computed defaults on a FRESH .env,
# but on an existing install only ADD them when missing — never clobber an operator's edits
# (this is what used to silently overwrite a hand-tuned CORS_ORIGINS on every run).
if [[ "$env_was_fresh" == true ]]; then
  set_or_append_env "$BACKEND_DIR/.env" "ENVIRONMENT" "production"
  set_or_append_env "$BACKEND_DIR/.env" "LOG_FORMAT" "json"
  set_or_append_env "$BACKEND_DIR/.env" "CORS_ORIGINS" "[\"http://$FRONTEND_HOST:$FRONTEND_PORT\"]"
else
  set_env_if_missing "$BACKEND_DIR/.env" "ENVIRONMENT" "production"
  set_env_if_missing "$BACKEND_DIR/.env" "LOG_FORMAT" "json"
  set_env_if_missing "$BACKEND_DIR/.env" "CORS_ORIGINS" "[\"http://$FRONTEND_HOST:$FRONTEND_PORT\"]"
fi
# Route the Enable Banking OAuth callback through the frontend origin (:3000) so the backend
# API can stay bound to loopback only. Preserve an operator's custom value; only write the
# default on a fresh install or migrate the old :8000 auto-default. Existing users must update
# the redirect URL in their Enable Banking application settings to match (see docs).
# No pipeline: under pipefail, grep finding no line (the case below exists for) ended the run here
# (#1894). Read as the app reads it (#2221), its last line, not the first.
current_redirect="$(env_last ENABLE_BANKING_REDIRECT_URL)"
if [[ -z "$current_redirect" ]]; then
  env_write fill "$BACKEND_DIR/.env" "ENABLE_BANKING_REDIRECT_URL" "http://$FRONTEND_HOST:$FRONTEND_PORT/api/v1/sync/callback"
elif [[ "$current_redirect" == *":8000/api/v1/sync/callback" ]]; then
  # Only the line the app reads it from (#2261): an earlier line of the operator's stays as it was.
  env_write last "$BACKEND_DIR/.env" "ENABLE_BANKING_REDIRECT_URL" "http://$FRONTEND_HOST:$FRONTEND_PORT/api/v1/sync/callback"
fi

if [[ -z "$(env_last API_TOKEN)" ]]; then
  env_write fill "$BACKEND_DIR/.env" "API_TOKEN" "$(generate_secret)"
fi

# EXPOSE_HOST controls the dashboard (frontend) bind address. Default 0.0.0.0 keeps LAN access
# working as before; set EXPOSE_HOST=127.0.0.1 to restrict the dashboard to loopback (e.g. when
# fronting it with your own reverse proxy). The backend API is always loopback-only. Written
# once — never clobber an operator's choice on update.
set_env_if_missing "$BACKEND_DIR/.env" "EXPOSE_HOST" "0.0.0.0"

# ROOT RUNS NO PYTHON OF THE SERVICE USER'S (#2162). Between installs backend/ is that user's, the
# venv and the interpreter it points at included, and what it put there outlives step 3's chown:
# `uv sync` leaves a .pth file it does not know, and root ran it in every `uv run` below. So once
# that user exists it gets what that Python writes back (BACKEND_HELD) and runs it as that user, with
# the uv cache and the managed Python an update gives it (and its home in that cache: it has none).
# The .env writes above stay this run's, made while only it could write backend/. A first install
# has no such user yet and runs as before.
log_step "Install backend dependencies"
# uv 0.13 downloads Python 3.15 by default, for which cffi, numpy, scipy and others have no wheels yet.
export UV_PYTHON='>=3.11,<3.15'
BACKEND_AS=()
if id -u balance >/dev/null 2>&1; then
  BACKEND_AS=(setsid -w runuser -u balance -- env HOME="$BACKEND_DIR/.uv-cache" UV_CACHE_DIR="$BACKEND_DIR/.uv-cache"
    UV_PYTHON_INSTALL_DIR="$BACKEND_DIR/.uv-python" UV_PYTHON="$UV_PYTHON")
  [[ -z "$SUDO" ]] || BACKEND_AS=("$SUDO" "${BACKEND_AS[@]}")
  backend_top_before="$(backend_top)"
  for held in "${BACKEND_HELD[@]}"; do
    if [[ -e "$BACKEND_DIR/$held" || -L "$BACKEND_DIR/$held" ]]; then
      ${SUDO} chown -R balance:balance "$BACKEND_DIR/$held"
    fi
  done
  ${SUDO} chown balance:balance "$BACKEND_DIR"
fi
backend_build uv sync --frozen

log_step "Heal a placeholder SECRET_KEY (re-encrypt at-rest secrets)"
# Mint a real key + re-encrypt the SECRET_KEY-derived secrets (2FA, notification targets) BEFORE the
# hardened startup validator runs, so re-running install.sh on an install still on the placeholder key
# doesn't fail to boot. Idempotent: a no-op once the key is real. If the rotation itself can't
# complete, STOP the install with the tool's recovery message rather than continuing into a state
# where the app won't boot. (Operator-invoked, same category as apply_update.sh — no boot-time heal.)
if ! backend_run uv run python -m scripts.rotate_secret --auto; then
  echo "ERROR: SECRET_KEY rotation failed — refusing to continue into a state where the app cannot boot." >&2
  echo "       Follow the recovery the tool printed above, then re-run install.sh." >&2
  exit 1
fi

# THE DATABASE'S COPIES ARE ENCRYPTED (#2081). Step 3's copy came from the tree as it was, which may
# predate that; it and every other copy still in plain SQLite is encrypted here, under the key the
# heal above settled, and what an interrupted copy left goes. Run as the heal is. Not fatal: the
# backend does the same when it starts.
log_step "Encrypt the database copies still in plain SQLite"
backend_run uv run python -m scripts.backup_copy seal \
  || echo "⚠  Encrypting the plain database copies failed; the backend tries again when it starts." >&2

# An install written before the .env.example generator learned to refuse an unrenderable default
# carries lines holding SOURCE TEXT instead of a path (`BASE_DIR / "data" / …`). config.py rejects
# the shape, substitutes the right default, and warns on EVERY process start. The lines are dead;
# this deletes them, backing .env up first. Deliberately not fatal: the app boots either way, and a
# cosmetic repair may never be the reason an install stops.
log_step "Remove any unevaluated defaults from .env"
backend_run uv run python -m scripts.heal_env_defaults --auto || true

log_step "Apply backend migrations and initialize database"
backend_run uv run alembic upgrade head
MIGRATED=1
# The schema now matches this code: the copy an in-app update that failed named is no longer the way
# back, and a later failure names its own (#1930; scripts/apply_update.sh writes the record). That
# update's status goes too, or the update card would still offer its restore command; a status that
# is not there reads as idle.
backend_run rm -f data/backups/pre-update/last-failed-update data/update_status.json
backend_run uv run python -m scripts.init_db

# Optional: reset categorisation to the curated-merchant baseline (opt-in via BALANCE_RESETCAT=1).
# For existing installs that need to converge on the curated taxonomy. Backup-safe —
# reset_categorisation.py snapshots the DB first; RESETCAT_YES=1 runs it non-interactively.
if [[ -n "${BALANCE_RESETCAT:-}" ]]; then
  log_step "Reset categorisation to the curated baseline (BALANCE_RESETCAT set; a DB backup is taken first)"
  backend_run env RESETCAT_YES=1 uv run python -m scripts.reset_categorisation \
    || echo "⚠  Categorisation reset failed; your data is intact (a backup was taken). Continuing." >&2
fi
# BACK IN THIS RUN'S HANDS, AS STEP 3 LEFT THEM, AND CHECKED (#2162). The chown keeps a mode, a link
# and a moved entry: so the step's first check runs again (step 5 writes .env as root, and a folder
# that user made writable lets it put a link there after any check), and the rest of backend/'s top
# must be what it was (steps 5 and 6 run backend/scripts and install backend/balance.service as root).
if [[ ${#BACKEND_AS[@]} -gt 0 ]]; then
  end_service_user_processes
  ${SUDO} chown "$INSTALL_OWNER":"$INSTALL_GROUP" "$BACKEND_DIR"
  for held in "${BACKEND_HELD[@]}"; do
    if [[ -e "$BACKEND_DIR/$held" || -L "$BACKEND_DIR/$held" ]]; then
      ${SUDO} chown -R "$INSTALL_OWNER":"$INSTALL_GROUP" "$BACKEND_DIR/$held"
    fi
  done
  refusal="$(env_ring_refusal)"
  if [[ -z "$refusal" && "$(backend_top)" != "$backend_top_before" ]]; then
    refusal="an entry at the top of $BACKEND_DIR was moved, replaced or added"
  fi
  if [[ -n "$refusal" ]]; then
    echo "ERROR: after the service user ran this step's Python: $refusal." >&2
    echo "       Steps 5 and 6 write .env and run and install files from backend/ as root, so this run" >&2
    echo "       stops here. Put it back (git -C $BACKEND_DIR status shows what changed) and re-run install.sh." >&2
    exit 1
  fi
fi
}

# Step 5: the dashboard — its packages, Chromium for PDFs, the landing page, Scalar, the build.
step_build() {
# On a low-memory host, stop the running services during the build so it isn't fighting them for
# RAM — measured 17 September 2026 on the project's own production box, the two together hold
# ~275 MB (backend 173 MB, frontend 102 MB). They are restarted at the end. The frontend no longer
# rebuilds on start, so this is the only build of the deploy. An update stopped them in step 3
# already, on any box (#2189); this is for a run where that stop did not take. A fresh install has
# no units yet.
#
# THE SAME THRESHOLD AS THE WARNING ABOVE, deliberately: a box told it has too little memory should
# also be given the memory back, and until now it was told and then left to build with the services
# still running. It was 2048, which was wrong twice — it is below the 2800 the warning uses, and
# `-lt` is strictly-less-than, so a box with exactly 2 GB (which reports exactly 2048, and is the
# size measured to fail) did not qualify for the help it most needed.
if [ "${usable_mb:-0}" -lt 2800 ]; then
  log_step "Free memory for the build (stop services on a low-memory host)"
  pause_alert_timers
  ${SUDO} systemctl stop balance-frontend.service balance.service 2>/dev/null || true
  SERVICES_STOPPED=1
fi

# Cap the V8 heap, which stops Node sizing it from physical RAM. Exported for all build steps.
#
# IT DOES NOT DECIDE WHETHER THE BUILD FITS, and this comment used to say it did. Measured 16-17
# September 2026 under real cgroups at 2 CPUs with swap forbidden: moving the cap between 1536 and
# 768 changed the peak by 73 MB, noise, because the memory is Turbopack's native allocation inside
# the Node process, which V8 flags cannot reach. The flag stays because it bounds the V8 half and
# costs nothing.
#
# WHAT THE BUILD ACTUALLY NEEDS: about 1.6 GB typical, and the requirement is 3 GB anyway. Cold
# builds vary by hundreds of megabytes run to run, and on a real 2 GB Debian VPS one passed 7 times
# in 10 -- which is not a requirement, only a coin toss with good odds. 3 GB is where the spread
# stops crossing the line.
export NODE_OPTIONS="--max-old-space-size=1536"

# THE ROUTES, AND THE DIFFERENCE IS AN ORDER OF MAGNITUDE OF MEMORY. Measured 16-17 September
# 2026: `npm ci` peaks at 1.1 GB and `next build` at ~1.6 GB on a machine that needs 3 GB, against
# a 23 MB download unpacked with an 8 MB peak. A smaller host does not reliably fit the build — a
# real 2 GB VPS passed 7 cold builds in 10. The dashboard comes, in this order:
#   - from the artefact BALANCE_PREBUILT_FRONTEND names (a version, a URL or a downloaded tarball);
#   - from the release step 3 put this tree on (#2085), its own bundle for this machine, where it
#     attaches one: a release before #2085 does not, and its helper cannot say (`--available`);
#     and where gh, logged in, can check who built it (#2221: `--available` answers 3 without);
#   - else from source, exactly as before.
# A bundle goes in only with --match-tree (#2085): one not built from this tree's frontend is
# refused before it is swapped in, and the run stops there. It used to go in unchecked, serving
# one version's dashboard over another's code. The landing is fetched or built only with
# LANDING_PAGE on: from the release, unless this box builds it with values of its own.
#
# THE NAMED ROUTE IS RECORDED (#1523): the artefact goes into backend/.env as
# BALANCE_PREBUILT_FRONTEND, where scripts/apply_update.sh reads it. The in-app button starts that
# script with none of this environment, so an update that had only the environment to go on built
# from source on the very host that could not. A tarball is recorded by its absolute path, since the
# update does not run from where this was started. Only this run's environment decides this run's
# route: a re-run without the variable leaves the record as it is. BALANCE_UPDATE_CHANNEL, which
# step 3 already followed, is recorded the same way (#2085), so the button's updates follow it too.
if [[ -n "${BALANCE_UPDATE_CHANNEL:-}" && "$(env_last BALANCE_UPDATE_CHANNEL)" != "$BALANCE_UPDATE_CHANNEL" ]]; then
  set_or_append_env "$BACKEND_DIR/.env" "BALANCE_UPDATE_CHANNEL" "$BALANCE_UPDATE_CHANNEL"
  echo "  update channel recorded in backend/.env: $BALANCE_UPDATE_CHANNEL"
fi
PREBUILT_FRONTEND="${BALANCE_PREBUILT_FRONTEND:-}"
if [[ -n "$PREBUILT_FRONTEND" && -f "$PREBUILT_FRONTEND" ]]; then PREBUILT_FRONTEND="$(realpath "$PREBUILT_FRONTEND")"; fi
RELEASE_SLUG="$(repo_web_url)"
RELEASE_SLUG="${RELEASE_SLUG#https://github.com/}"
FRONTEND_ROUTE=source
if [[ -n "$PREBUILT_FRONTEND" ]]; then
  FRONTEND_ROUTE=named
elif [[ -n "${RELEASE_TAG:-}" && -n "$RELEASE_SLUG${BALANCE_RELEASE_DOWNLOADS:-}" ]]; then
  bundle_answer=0
  BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$ROOT_DIR/scripts/install_prebuilt_bundle.sh" --available --version "${RELEASE_TAG#v}" \
    || bundle_answer=$?
  if [[ "$bundle_answer" -eq 0 ]]; then
    FRONTEND_ROUTE=release
  elif [[ "$bundle_answer" -eq 3 ]]; then
    ui_note 5 warn "The release's ready-made dashboard is built here instead: checking who built it needs gh, logged in."
  fi
fi
LANDING_ROUTE=off
if landing_page_on; then
  LANDING_ROUTE=source
  if [[ -n "${RELEASE_TAG:-}" && -n "$RELEASE_SLUG${BALANCE_RELEASE_DOWNLOADS:-}" ]] && ! landing_build_values \
    && BALANCE_REPO_SLUG="$RELEASE_SLUG" \
    bash "$ROOT_DIR/scripts/install_prebuilt_bundle.sh" --available --landing --version "${RELEASE_TAG#v}"; then
    LANDING_ROUTE=release
  fi
fi

# FOUR LONG JOBS, A LINE EACH (#2084), so minutes of building are not one line that seems to hang.
# A deployed bundle has no packages and no build: it stands in their place. No landing, no line.
if [[ "$FRONTEND_ROUTE" == source ]]; then
  step_jobs=("Dashboard packages" "PDF renderer")
else
  step_jobs=("Prebuilt dashboard" "PDF renderer")
fi
if [[ "$LANDING_ROUTE" != off ]]; then
  step_jobs+=("Landing page")
fi
if [[ "$FRONTEND_ROUTE" == source ]]; then
  step_jobs+=("Dashboard build")
fi
ui_jobs "${step_jobs[@]}"

# NO FILE OF THE SERVICE USER'S REACHES A BUILD AS ROOT (#2220). frontend/ and landing/ are that
# user's between runs, and the builds read what nobody tracks there: npm its `.npmrc`, Next every
# `.env*` file, whose lines it puts in the environment of the build and its workers (NODE_OPTIONS,
# LD_PRELOAD), vite the landing's. So once that user exists, the folders a build from source reads
# are lent to it, as step 4 lends backend/'s, and the packages, the PDF renderer's browser and the
# builds run as it (BUILD_AS), its npm cache and home in the first of them. Root then runs nothing
# such a build left: the renderer's system libraries, which only root installs, are left to the
# renderer's own warning. The end of the step takes the folders back and checks them. `.env.local`
# is written first, while frontend/ is still root's.
if [[ ! -f "$FRONTEND_DIR/.env.local" ]]; then
  cp "$FRONTEND_DIR/.env.local.example" "$FRONTEND_DIR/.env.local"
fi
set_or_append_env "$FRONTEND_DIR/.env.local" "NEXT_PUBLIC_API_URL" "http://$FRONTEND_HOST:8000"
BUILD_AS=()
LENT=()
if id -u balance >/dev/null 2>&1; then
  [[ "$FRONTEND_ROUTE" != source ]] || LENT+=("$FRONTEND_DIR")
  [[ "$LANDING_ROUTE" != source ]] || LENT+=("$ROOT_DIR/landing")
fi
if [[ ${#LENT[@]} -gt 0 ]]; then
  BUILD_AS=(setsid -w runuser -u balance -- env HOME="${LENT[0]}/.npm-cache" npm_config_cache="${LENT[0]}/.npm-cache")
  [[ -z "$SUDO" ]] || BUILD_AS=("$SUDO" "${BUILD_AS[@]}")
  ${SUDO} chown -R balance:balance "${LENT[@]}"
fi

if [[ "$FRONTEND_ROUTE" == named ]]; then
  log_step "Deploy the prebuilt frontend bundle (no build on this host)"
  bash "$ROOT_DIR/scripts/install_prebuilt_bundle.sh" --source "$PREBUILT_FRONTEND" --match-tree
  if [[ "$(env_last BALANCE_PREBUILT_FRONTEND)" != "$PREBUILT_FRONTEND" ]]; then
    set_or_append_env "$BACKEND_DIR/.env" "BALANCE_PREBUILT_FRONTEND" "$PREBUILT_FRONTEND"
  fi
  echo "  recorded in backend/.env: updates and rollbacks take this route too"
elif [[ "$FRONTEND_ROUTE" == release ]]; then
  log_step "Deploy the dashboard of release $RELEASE_TAG (no build on this host)"
  BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$ROOT_DIR/scripts/install_prebuilt_bundle.sh" --version "${RELEASE_TAG#v}" --match-tree
else
  log_step "Install frontend dependencies"
  # From the lockfile only (#1756): `npm ci` installs exactly the versions and integrity hashes it
  # records, and stops when it is missing. The `npm install` this fell back to would resolve anew.
  (cd "$FRONTEND_DIR" && build_as npm ci)
fi
# The packages an earlier build left belong to no bundle that serves (#2085), and the PDF
# renderer's browser below, and the landing prerender, take their Playwright from them first.
if [[ "$FRONTEND_ROUTE" != source ]]; then
  ${SUDO} rm -rf "$FRONTEND_DIR/node_modules"
fi

# PDF report export renders via a headless Playwright Chromium (the /render/report-pdf
# route), AND the landing SEO prerender (landing/scripts/prerender.mjs) reuses this same
# browser — so it MUST be installed BEFORE the landing build below, or a fresh box would
# silently ship a client-only SPA shell with no SEO. The frontend service also re-runs
# `playwright install` on every start (ExecStartPre) to cover Playwright version bumps;
# the one-time `--with-deps` apt libraries are installed here.
ui_job "PDF renderer"
log_step "Install Playwright browser (Chromium) for PDF rendering + landing prerender"
# Install into the service-owned path (matches balance-frontend.service) so the non-root
# service user can read the browser under sandboxing.
export PLAYWRIGHT_BROWSERS_PATH="$FRONTEND_DIR/.playwright-browsers"
# Built from source, its Playwright is the service user's npm's (above); a bundle's came verified.
if [[ "$FRONTEND_ROUTE" == source ]]; then
  build_as bash "$ROOT_DIR/scripts/install_pdf_renderer_deps.sh"
else
  bash "$ROOT_DIR/scripts/install_pdf_renderer_deps.sh"
fi

if [[ "$LANDING_ROUTE" == release ]]; then
  ui_job "Landing page"
  log_step "Deploy the landing page of release $RELEASE_TAG (no build on this host)"
  BALANCE_REPO_SLUG="$RELEASE_SLUG" bash "$ROOT_DIR/scripts/install_prebuilt_bundle.sh" --landing --version "${RELEASE_TAG#v}" --match-tree
elif [[ "$LANDING_ROUTE" == source ]]; then
  ui_job "Landing page"
  log_step "Build landing page"
  LANDING_DIR="$ROOT_DIR/landing"
  (cd "$LANDING_DIR" && build_as npm ci)
  # PLAYWRIGHT_BROWSERS_PATH (exported above) points the SEO prerender at the Chromium we
  # just installed; PRERENDER_STRICT=1 makes a missing/unlaunchable browser FAIL the build
  # loudly instead of silently skipping prerender and shipping a no-SEO shell.
  (cd "$LANDING_DIR" && build_as PRERENDER_STRICT=1 BALANCE_LANDING_COMMIT="${LANDING_COMMIT:-}" npm run build)
else
  log_step "Skip the landing page (LANDING_PAGE is off, so the app does not serve it)"
fi

log_step "Self-host the Scalar API-docs UI bundle (no CDN at runtime)"
bash "$ROOT_DIR/backend/scripts/install_scalar_assets.sh" || true

if [[ "$FRONTEND_ROUTE" == source ]]; then
  ui_job "Dashboard build"
  log_step "Build frontend"
  # No telemetry (#1961): `next build` reports usage to Vercel unless this is set.
  (cd "$FRONTEND_DIR" && build_as NEXT_TELEMETRY_DISABLED=1 npm run build)
else
  log_step "Skip the frontend build (the prebuilt bundle is already in place)"
fi
# BACK IN THIS RUN'S HANDS, AND CHECKED (#2220): no process of the service user's left, the folders
# root's and closed to others again, and every tracked file what step 3 compared, since step 6
# installs files of the tree as root (frontend/balance-frontend.service among them).
if [[ ${#LENT[@]} -gt 0 ]]; then
  end_service_user_processes
  ${SUDO} chown -R "$INSTALL_OWNER":"$INSTALL_GROUP" "${LENT[@]}"
  ${SUDO} chmod -R go-w "${LENT[@]}"
  refusal="$(anchor_tree_refusal)"
  if [[ -n "$refusal" ]]; then
    echo "ERROR: after the service user's build, $refusal." >&2
    echo "       Step 6 installs files of this tree as root, so this run stops here; run the installer again." >&2
    exit 1
  fi
fi
}

# Step 6: the services — their users and sandbox, HTTPS, the health check, the restart, and the wait.
step_start() {
log_step "Harden and install systemd services (dedicated non-root user + sandboxing)"
# Creates the 'balance' system user, relocates the Python interpreter to a path the non-root
# user can read, chowns the app + data, installs a narrowly-scoped sudoers entry, and installs
# the sandboxed unit files (see scripts/migrate_to_hardened_service.sh). Idempotent — safe on
# both fresh installs and updates.
# ROOT TAKES ITS COPIES BEFORE THE TREE CHANGES HANDS (#2190). The hardening step gives the tree to
# the service user, and further down this step installs files of it that root runs: the TLS tool and
# the off-site script, and the renewal's and the health check's units. Rewritten in between, a unit's
# `ExecStartPre=+…` ran as root. So they are copied here, while step 3's owner holds the tree, into a
# folder only root reads, and installed from there.
FROM_TREE="$(${SUDO} mktemp -d)"
for from_tree in scripts/local_tls.sh scripts/backup_offsite.sh deploy/systemd/balance-tls-renew.service \
  deploy/systemd/balance-tls-renew.timer deploy/systemd/balance-health.service deploy/systemd/balance-health.timer; do
  ${SUDO} install -D -m 0644 "$ROOT_DIR/$from_tree" "$FROM_TREE/$from_tree"
done
${SUDO} bash "$ROOT_DIR/scripts/migrate_to_hardened_service.sh"

# ── HTTPS on the LAN, by default (#1764) ──────────────────────────────────────
# The owner's decision of 28 September 2026: the dashboard answers HTTPS with a certificate this
# installation makes itself. A certificate alone does not give a browser what HTTPS is for here —
# the service worker, the installable app and passkeys need a connection the browser TRUSTS — so
# the installation makes its own certificate authority, which the owner installs once on each
# device (docs/self-hosting/expose.md says how, per platform), and a certificate for this box's
# name signed by it. The authority may vouch for this box's names and addresses only
# (NameConstraints). Its key stays root's (0600, /etc/balance/tls, outside backend/data); the
# certificate lives 397 days and a daily timer renews it 30 days before it runs out.
#
# Plain HTTP on the LAN port is sent to HTTPS; loopback keeps plain HTTP, which everything inside
# the box uses (the PDF renderer, the demo, the smoke checks).
#
# THREE RULES, READ OFF THE BOX (#1814, the owner's decision of 30 September 2026). The one-liner
# runs with no terminal to ask, and a question answered on every update is answered wrongly once.
#   1. An update never changes the name existing passkeys work under. The database does not record
#      the name a passkey was enrolled for, so an empty WEBAUTHN_RP_ID is filled only while there
#      are none; with one or more, or when they cannot be counted, it stays empty and the app keeps
#      taking the name from the address the visitor comes in on, as it did when they were made.
#   2. A proxy outside the box in TRUSTED_PROXY_IPS does TLS: no local certificate authority, and
#      TLS_CERT_FILE, TLS_KEY_FILE and TLS_CA_FILE emptied together, so the choice shows and every
#      later run makes it again. WEBAUTHN_* is left alone, but for the name this installer wrote
#      for its own certificate, which goes while there are no passkeys (#2083).
#   3. Reached directly, with no passkeys: HTTPS on the automatic name, and that name for passkeys.
# A certificate TLS_CERT_FILE names stays, with its key and authority (a proxy may forward to the
# box's own HTTPS, docs/self-hosting/expose.md); so do WEBAUTHN_RP_ID and WEBAUTHN_ORIGIN when set.
# An empty TLS_CERT_FILE keeps local TLS off, with its key and authority emptied too.
# BALANCE_TLS_NEW_CA=1 is the one way to a new name.
# What this cannot see: a proxy on the box itself is loopback, like no proxy at all. Rule 1 covers
# it once there is a passkey; before that, expose.md says how to turn local TLS off.
TLS_DIR="/etc/balance/tls"
TLS_TOOL="/usr/local/sbin/balance-local-tls"
TLS_NAME=""
log_step "HTTPS for the dashboard (this installation's own certificate authority)"
# A ROOT-OWNED COPY: the renewal timer runs it as root, and a root job never runs a file the service
# user can rewrite (the tree under /opt/balance is balance's).
${SUDO} install -m 0755 -o root -g root "$FROM_TREE/scripts/local_tls.sh" "$TLS_TOOL"
TLS_PROXIES="$(proxies_outside_the_box | paste -sd ' ' -)"
TLS_RP_ID="$(env_last WEBAUTHN_RP_ID)"
if [[ -n "$TLS_RP_ID" ]]; then
  TLS_PASSKEY_NAME="kept: $TLS_RP_ID, the WEBAUTHN_RP_ID in backend/.env"
else
  TLS_PASSKEY_NAME="left empty, as it was: the app takes it from the address you come in on"
fi
if [[ -n "$TLS_PROXIES" ]]; then
  TLS_REACHED="through a proxy, $TLS_PROXIES (TRUSTED_PROXY_IPS in backend/.env)"
  TLS_CERT="$(env_last TLS_CERT_FILE)"
  if [[ -z "$TLS_CERT" ]]; then
    local_tls_off
    TLS_BY="the proxy; local TLS is off (TLS_CERT_FILE, TLS_KEY_FILE and TLS_CA_FILE empty in backend/.env)"
  else
    TLS_BY="this box as well, with the certificate TLS_CERT_FILE names in backend/.env (kept)"
  fi
  if [[ -n "${BALANCE_TLS_NEW_CA:-}" ]]; then
    echo "  BALANCE_TLS_NEW_CA is set, but this box is reached through a proxy: no authority is made."
    ui_note 6 warn "BALANCE_TLS_NEW_CA is set, but a proxy does HTTPS here: no authority is made."
  fi
  # BEHIND A PROXY THE PASSKEY NAME IS EMPTY (#2083, the owner's decision of 5 October 2026): the
  # app takes it from the address you come in on. A first install is reached directly, since the
  # proxy's address goes into TRUSTED_PROXY_IPS after it, and wrote its certificate's name; that
  # name, the one this installer's authority carries, is emptied again while there are no passkeys
  # (rule 1). Any other name is an operator's and stays. A WEBAUTHN_ORIGIN on that name goes with it,
  # also once an earlier run emptied the name alone: the app answers a set origin first (#2166).
  tls_own_name="$(sed -n '/^DNS:/{s///p;q}' "$TLS_DIR/names" 2>/dev/null || true)"
  tls_rp_id="$(env_last WEBAUTHN_RP_ID)"
  tls_origin_host="$(env_last WEBAUTHN_ORIGIN)"
  tls_origin_host="${tls_origin_host#*://}"
  tls_origin_host="${tls_origin_host%%/*}"
  tls_origin_host="${tls_origin_host%:*}"
  tls_own_origin=""
  [[ -n "$tls_own_name" && "${tls_origin_host,,}" == "${tls_own_name,,}" ]] && tls_own_origin=1
  if [[ -n "$tls_own_name" && ( "$tls_rp_id" == "$tls_own_name" || ( -z "$tls_rp_id" && -n "$tls_own_origin" ) ) ]]; then
    TLS_PASSKEYS="$(passkeys_on_record 2>/dev/null || true)"
    [[ "$TLS_PASSKEYS" =~ ^[0-9]+$ ]] || TLS_PASSKEYS=""
    if [[ "$TLS_PASSKEYS" == 0 ]]; then
      [[ -z "$tls_own_origin" ]] || env_after_hardening set "$BACKEND_DIR/.env" "WEBAUTHN_ORIGIN" ""
      if [[ "$tls_rp_id" == "$tls_own_name" ]]; then
        env_after_hardening set "$BACKEND_DIR/.env" "WEBAUTHN_RP_ID" ""
        TLS_PASSKEY_NAME="emptied: $tls_own_name was this installer's own, for its certificate, and behind"
        TLS_PASSKEY_NAME+=$'\n    the proxy the app takes it from the address you come in on (there are no passkeys yet)'
      fi
    fi
  fi
elif env_set_empty TLS_CERT_FILE; then
  TLS_REACHED="directly (TRUSTED_PROXY_IPS names no proxy outside this box)"
  local_tls_off
  TLS_BY="nobody on this box; local TLS is off (TLS_CERT_FILE, TLS_KEY_FILE and TLS_CA_FILE empty in backend/.env)"
else
  TLS_REACHED="directly (TRUSTED_PROXY_IPS names no proxy outside this box)"
  TLS_NAME="$(tls_name_for "$FRONTEND_HOST")"
  tls_args=(--dir "$TLS_DIR" --key-group balance-frontend --name "$TLS_NAME")
  for tls_ip in $(hostname -I 2>/dev/null || true); do
    [[ "$tls_ip" == fe80:* ]] || tls_args+=(--ip "$tls_ip")
  done
  # 0755: the frontend's user reaches its key file below it; every secret in here is 0600 or 0640.
  ${SUDO} install -d -m 0755 /etc/balance
  if [[ -n "${BALANCE_TLS_NEW_CA:-}" ]]; then
    tls_args+=(--new-ca)
  fi
  ${SUDO} "$TLS_TOOL" ensure "${tls_args[@]}"
  # From here on the name is the one the certificate carries: an authority made earlier for another
  # name keeps it until a new authority is asked for (BALANCE_TLS_NEW_CA). The first DNS line, by a
  # sed that stops there: piped into `head` under pipefail, a sed still writing died of SIGPIPE (#1894).
  TLS_NAME="$(sed -n '/^DNS:/{s///p;q}' "$TLS_DIR/names")"
  TLS_BY="this box, with its own certificate for $TLS_NAME"
  env_after_hardening if-missing "$BACKEND_DIR/.env" "TLS_CERT_FILE" "$TLS_DIR/server.crt"
  env_after_hardening if-missing "$BACKEND_DIR/.env" "TLS_KEY_FILE" "$TLS_DIR/server.key"
  env_after_hardening if-missing "$BACKEND_DIR/.env" "TLS_CA_FILE" "$TLS_DIR/ca.crt"
  # PASSKEYS ARE ENROLLED FOR THAT NAME. The backend learns a visitor's address from the server in
  # front of it and then does not take the forwarded host from a visitor off the box, so with no
  # relying party stated it derived the loopback address, which a browser refuses. Written only
  # while there are no passkeys (rule 1; an operator's own value stays); anew with a new
  # authority, which is a new name.
  TLS_PASSKEYS=""
  if [[ -n "${BALANCE_TLS_NEW_CA:-}" || -z "$TLS_RP_ID" ]]; then
    TLS_PASSKEYS="$(passkeys_on_record 2>/dev/null || true)"
    [[ "$TLS_PASSKEYS" =~ ^[0-9]+$ ]] || TLS_PASSKEYS=""
  fi
  if [[ -n "${BALANCE_TLS_NEW_CA:-}" ]]; then
    env_after_hardening set "$BACKEND_DIR/.env" "WEBAUTHN_RP_ID" "$TLS_NAME"
    TLS_PASSKEY_NAME="set to $TLS_NAME (BALANCE_TLS_NEW_CA)"
    if [[ "$TLS_PASSKEYS" != 0 ]]; then
      echo "  WARNING: passkeys now work under $TLS_NAME only. Those registered under the old name"
      echo "  (${TLS_PASSKEYS:-a number that could not be read} here) stop working: remove them and"
      echo "  register them again at https://$TLS_NAME:$FRONTEND_PORT (Settings → Security → App lock)."
      ui_note 6 warn "Passkeys now work under $TLS_NAME only: register the old ones again there."
    fi
  elif [[ -n "$TLS_RP_ID" ]]; then
    :
  elif [[ "$TLS_PASSKEYS" == 0 ]]; then
    env_after_hardening if-missing "$BACKEND_DIR/.env" "WEBAUTHN_RP_ID" "$TLS_NAME"
    TLS_PASSKEY_NAME="set to $TLS_NAME (there are no passkeys yet)"
  else
    if [[ "$TLS_PASSKEYS" == 1 ]]; then
      TLS_PASSKEY_NAME="left empty, because 1 passkey exists"
    elif [[ -n "$TLS_PASSKEYS" ]]; then
      TLS_PASSKEY_NAME="left empty, because $TLS_PASSKEYS passkeys exist"
    else
      TLS_PASSKEY_NAME="left empty, because the number of passkeys could not be read"
    fi
    TLS_PASSKEY_NAME+=$'.\n    An update never changes the name passkeys work under; the app keeps taking it from the\n'
    TLS_PASSKEY_NAME+="    address you come in on, as it did when they were registered."
  fi
  ${SUDO} cp "$FROM_TREE/deploy/systemd/balance-tls-renew.service" \
             "$FROM_TREE/deploy/systemd/balance-tls-renew.timer" /etc/systemd/system/
  ${SUDO} systemctl daemon-reload
  ${SUDO} systemctl enable --now balance-tls-renew.timer
  if [[ "$TLS_NAME" == *.local ]] && ! systemctl is-active --quiet avahi-daemon 2>/dev/null; then
    echo "  Note: $TLS_NAME is an mDNS name, and no mDNS responder (avahi-daemon) runs here, so other"
    echo "  devices may not find it. Install one (sudo apt-get install -y avahi-daemon), or put a reverse"
    echo "  proxy with a name of its own in front (docs/self-hosting/expose.md)."
    ui_note 6 warn "Other devices may not find $TLS_NAME: install avahi-daemon (docs/self-hosting/expose.md)."
  fi
fi
if [[ -n "$(env_last TLS_CERT_FILE)" && -z "$(env_last TLS_KEY_FILE)" ]] \
  || [[ -z "$(env_last TLS_CERT_FILE)" && -n "$(env_last TLS_KEY_FILE)" ]]; then
  echo "  WARNING: TLS_CERT_FILE and TLS_KEY_FILE in backend/.env are not set together; the dashboard"
  echo "  does not start until both name a file or both are empty (docs/self-hosting/expose.md)."
  ui_note 6 warn "TLS_CERT_FILE and TLS_KEY_FILE in backend/.env must be set together, or both left empty."
fi
echo "  Reached: $TLS_REACHED"
echo "  HTTPS: $TLS_BY"
echo "  Passkey name: $TLS_PASSKEY_NAME"

${SUDO} systemctl enable balance.service balance-frontend.service
# ANOTHER PROGRAM ON THE DASHBOARD'S PORT (#1894): the frontend would restart until someone read its
# journal. Asked only while Balance's own frontend is not the one answering there.
if [[ "$(${SUDO} systemctl is-active balance-frontend.service 2>/dev/null || true)" != active ]] \
  && command -v ss >/dev/null 2>&1 && [[ -n "$(${SUDO} ss -ltnH "sport = :$FRONTEND_PORT" 2>/dev/null || true)" ]]; then
  echo "Port $FRONTEND_PORT is in use by another program, so the dashboard cannot start there:" >&2
  ${SUDO} ss -ltnp "sport = :$FRONTEND_PORT" >&2 || true
  exit 1
fi
# restart (not just enable --now) so an UPDATE of an already-running install actually loads
# the freshly built backend + frontend; on a first install this simply starts them.
# MARKED BEFORE, NOT AFTER: a restart stops the old backend before it starts the new one, so a
# start that fails (an ExecStartPre refusing as the service user, a path the sandbox refuses)
# leaves nothing running, and errexit ends the run on the restart's own line. Marked after it,
# the error box said Balance still ran the version from before.
RESTARTED=1
${SUDO} systemctl restart balance.service balance-frontend.service

# ── The health check, on by default ───────────────────────────────────────────
# IT ONLY TALKS TO THIS BOX. That is the line, and it is not "optional versus required": a check
# that queries our own app is the app noticing it is broken, not something done with anybody's
# data. So it goes on without asking. The failure it exists for is a page that answers 200 while
# every stylesheet and script it names answers 400 — measured on the development box in August
# 2026, unnoticed for two days, with every other check green throughout (#537, #538, #540).
#
# `enable --now` rather than a bare enable: the first run should not wait for a reboot.
# Turning it off is one line and breaks nothing: sudo systemctl disable --now balance-health.timer
log_step "Install the health check (on by default — it only talks to this box)"
${SUDO} cp "$FROM_TREE/deploy/systemd/balance-health.service" \
           "$FROM_TREE/deploy/systemd/balance-health.timer" /etc/systemd/system/
${SUDO} systemctl daemon-reload
# Started at the end of the run with the others (#2190): started here, it checked a backend that
# was still starting, and a timer past its interval fires at once.
${SUDO} systemctl enable balance-health.timer
[[ " ${ALERT_TIMERS[*]} " == *" balance-health.timer "* ]] || ALERT_TIMERS+=(balance-health.timer)

# ── Off-site backup: named, never assumed ─────────────────────────────────────
# THIS ONE SENDS THE DATABASE SOMEWHERE ELSE, so it is never switched on quietly, and it cannot be
# switched on blind anyway — it needs a destination only the operator can supply.
#
# IT NO LONGER ASKS, AND THE GUARD IT USED TO ASK BEHIND IS WHY. `[ -t 0 ]` means "only when
# someone is watching", which is exactly inverted for the case it was written for: `curl … | bash`
# has a pipe on stdin and skipped the question entirely, while an operator UPDATING an existing
# install from a terminal was stopped dead — after both services had already been restarted.
# An installer that can block is an installer that can be left half-applied, and the half it stops
# in is the half where the box is already running new code.
#
# So the paragraph stays and the question goes. Nothing is recorded, because nothing was decided:
# `check_installed_units.sh` then reports the two units as absent rather than declined, which is
# the truthful state and the same thing it says about every other unit nobody installed. A marker
# written by an earlier install is still honoured there — this stops writing one, not reading one.
#
# Printed only while the timer is absent, so a box that HAS set it up does not read the paragraph
# on every update.
if [ ! -e /etc/systemd/system/balance-backup-offsite.timer ]; then
  log_step "Off-site backup (this one leaves the machine — not set up here)"
  echo "  Every local snapshot sits on the same disk as the database it protects."
  echo "  An off-site copy needs a destination you supply (an rclone crypt remote),"
  echo "  so it is never switched on for you. To set one up:"
  echo "    docs/self-hosting/backup-and-recovery.md"
  # On screen once, on a new installation; an update leaves it to the log.
  if [[ "$IS_UPDATE" != true ]]; then
    ui_note 6 plain "Off-site backup is not set up: docs/self-hosting/backup-and-recovery.md"
  fi
fi
# ROOT'S OWN COPY OF THE OFF-SITE SCRIPT (#1930), put in place on every run as the TLS tool is: the
# off-site unit runs as root, for root's rclone.conf, and a root job never runs a file the service
# user can rewrite. A unit set up before ran the script in the tree, its destination written in by
# hand; only its ExecStart line is pointed at the copy, the rest stays as the operator wrote it.
OFFSITE_TOOL="/usr/local/sbin/balance-backup-offsite"
OFFSITE_UNIT="/etc/systemd/system/balance-backup-offsite.service"
${SUDO} install -m 0755 -o root -g root "$FROM_TREE/scripts/backup_offsite.sh" "$OFFSITE_TOOL"
if ${SUDO} grep -q '^ExecStart=.*/scripts/backup_offsite\.sh' "$OFFSITE_UNIT" 2>/dev/null; then
  ${SUDO} sed -i "s|^ExecStart=.*/scripts/backup_offsite\.sh.*\$|ExecStart=$OFFSITE_TOOL $ROOT_DIR|" "$OFFSITE_UNIT"
  ${SUDO} systemctl daemon-reload
  echo "  The off-site backup unit now runs root's own copy of its script, $OFFSITE_TOOL."
fi
${SUDO} rm -rf "$FROM_TREE"

log_step "Wait for service health"
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if ! curl -fsS "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
  echo "Backend health check failed. Inspect logs:" >&2
  echo "  ${SUDO} journalctl -u balance.service -n 200 --no-pager" >&2
  exit 1
fi

# Also wait for the frontend to answer (it serves the dashboard the user actually opens).
# A frontend hiccup shouldn't abort an otherwise-good install, so this only warns.
FRONTEND_OK=false
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$FRONTEND_PORT" >/dev/null 2>&1; then
    FRONTEND_OK=true
    break
  fi
  sleep 1
done

DASHBOARD_URL="http://$FRONTEND_HOST:$FRONTEND_PORT"
if [[ -n "$TLS_NAME" ]]; then
  DASHBOARD_URL="https://$TLS_NAME:$FRONTEND_PORT"
fi

# THE CLOSING LINES OF THE INSTALLERS BEFORE #1894, kept for the log: the box says the short form
# on screen; the way to trust the local authority, its fingerprint, the systemctl commands and the
# paragraph on a proxy are here and in docs/self-hosting/expose.md.
echo
if [[ -n "${NOT_UPDATED:-}" ]]; then
  echo "⚠  Balance was rebuilt but NOT updated ($NOT_UPDATED)."
  echo "   The code is what was already in $INSTALL_DIR. To update, commit or stash those"
  echo "   changes and re-run, or use the one-liner: wget -qO- https://meetbalance.app/install.sh | bash"
elif [[ "$IS_UPDATE" == "true" ]]; then
  echo "✅ Balance update complete — the dashboard is ready again."
  echo "   Open it (or refresh your browser): $DASHBOARD_URL"
else
  echo "✅ Balance installation complete."
  echo "   Dashboard URL: $DASHBOARD_URL"
fi
if [[ -n "$TLS_NAME" ]]; then
  echo
  echo "   HTTPS with this installation's own certificate authority. Install the authority once on"
  echo "   each device you use (how, per platform: docs/self-hosting/expose.md, \"Trust the local CA\"):"
  echo "     download: $DASHBOARD_URL/balance-local-ca.crt   (or copy $TLS_DIR/ca.crt)"
  echo "     SHA-256 fingerprint to compare: $(${SUDO} "$TLS_TOOL" fingerprint --dir "$TLS_DIR")"
  echo "   Passkeys and the installable app work at $DASHBOARD_URL once it is trusted."
elif [[ -n "$HOST_IP" ]]; then
  echo "   Dashboard URL (LAN): http://$HOST_IP:$FRONTEND_PORT"
fi
if [[ "$FRONTEND_OK" != "true" ]]; then
  echo
  echo "⚠  The frontend did not respond yet on port $FRONTEND_PORT. Give it a few more seconds,"
  echo "    then refresh. If it stays down, check: ${SUDO} journalctl -u balance-frontend.service -n 200 --no-pager"
  ui_note 6 warn "The dashboard did not answer yet. Give it a few seconds, then refresh."
fi
echo
echo "Useful commands:"
echo "  ${SUDO} systemctl status balance.service balance-frontend.service"
echo "  ${SUDO} journalctl -u balance.service -u balance-frontend.service -n 200 --no-pager"
# BEHIND A REVERSE PROXY THERE IS ONE LINE TO SET, and this is the moment the person who needs it
# is reading (#1116). Both services read TRUSTED_PROXY_IPS from backend/.env: the frontend to
# decide whose X-Forwarded-Host / -Proto to believe, the backend for the client IP, the passkey
# RP ID and the cookie's Secure flag. Reaching the dashboard directly needs nothing.
echo
echo "Reaching Balance through a reverse proxy (TLS in front of port $FRONTEND_PORT)?"
echo "  Add the proxy's IP to TRUSTED_PROXY_IPS in $INSTALL_DIR/backend/.env (keep 127.0.0.1,::1),"
echo "  then restart both: ${SUDO} systemctl restart balance.service balance-frontend.service"
echo "  A trusted proxy may keep talking plain HTTP to port $FRONTEND_PORT; docs/self-hosting/expose.md"
echo "  has the settings, and how to turn local TLS off behind it."
echo "  Opening the dashboard directly at the URL above? Nothing to set."
}

# A RUN FROM A FILE RUNS FROM A COPY ONLY ITS OWN USER CAN WRITE (#2220). bash reads a script while
# it runs it, a command at a time, and /opt/balance/install.sh is the service user's between runs:
# step 3's reset rewrote it in the middle of the run, as a process of that user's could, and bash ran
# whatever then stood at its offset. So the run copies itself into a folder of its own (0700; in
# /run as root) and runs that, with ROOT_DIR still the folder it was started from. The copy goes as
# soon as it runs (bash keeps it open). Piped, there is no file to rewrite. A file the service user
# owns may be rewritten before root even starts it, so updating.md names the one-liner for a re-run.
run_from_a_copy() {
  if [[ -z "$ROOT_DIR" || ! -f "${BASH_SOURCE[0]}" ]]; then
    return 0
  fi
  if [[ -n "${BALANCE_INSTALL_STARTED_IN:-}" && "${BASH_SOURCE[0]%/*}" == */balance-install.?????? ]]; then
    ROOT_DIR="$BALANCE_INSTALL_STARTED_IN"
    BACKEND_DIR="$ROOT_DIR/backend"
    FRONTEND_DIR="$ROOT_DIR/frontend"
    RUNNING_INSTALLER="$(sha256sum <"${BASH_SOURCE[0]}")"
    rm -rf "${BASH_SOURCE[0]%/*}"
    unset BALANCE_INSTALL_STARTED_IN
    take_over_from_the_run_before
    return 0
  fi
  exec_a_copy "${BASH_SOURCE[0]}" "$ROOT_DIR" "$@"
}

# exec_a_copy <installer> <folder the run was started from> ARGS…: runs a copy of that installer in
# a folder of its own, as run_from_a_copy says, in place of this process.
exec_a_copy() {
  local src="$1" started_in="$2" copy base=/run
  shift 2
  [[ -w "$base" ]] || base="${TMPDIR:-/tmp}"
  copy="$(mktemp -d "$base/balance-install.XXXXXX")"
  # The guard hook follows only `cp "${BASH_SOURCE[0]}"` into a copy of a computed name; the fetched
  # installer is always $INSTALL_DIR/install.sh, so its copy is spelled install.sh.
  if [[ "$src" == "${BASH_SOURCE[0]}" ]]; then
    cp "${BASH_SOURCE[0]}" "$copy/${BASH_SOURCE[0]##*/}"
  else
    cp "$src" "$copy/install.sh"
  fi
  # The token goes to the copy in a file of its own, read at its start and removed with the copy:
  # never in the copy's command line, which every user of the box can read for the whole run.
  local -a args=()
  local a
  if [[ -n "$GH_TOKEN" ]]; then
    (umask 077 && printf '%s\n' "$GH_TOKEN" >"$copy/token")
    export BALANCE_GH_TOKEN_FILE="$copy/token"
    for a in "$@"; do
      [[ "$a" != -* || "$a" == --token-file=* ]] || args+=("$a")
    done
  else
    args=("$@")
  fi
  BALANCE_INSTALL_STARTED_IN="$started_in" exec bash "$copy/${src##*/}" ${args[@]+"${args[@]}"}
}

# AN INSTALLER CHANGE TAKES ONE RUN (#2286). bash runs the installer it started from, and step 3
# fetches the tree with a newer one: a run that went on built the new tree with the old steps (on
# 18 October 2026 step 6 stopped on a script the new tree no longer has, and Balance stayed down
# until a second run). So when the tree's install.sh is not the file this run started from, the run
# hands over to it after step 3, with the same arguments and environment, once: the run it starts
# never hands over again. By then step 3 has given the tree to this run's owner and compared it with
# the commit root read (anchor_tree_refusal), so it is the same file step 5 would run scripts from.
# Only to an installer that carries the line below, the same at column 0: one without it (every
# release before #2286) does not know this hand-over, and as root would lose the token, leave the
# timers stopped and run git on a .git the service user controls. Then this run goes on, and the next
# run is the fetched installer's. What this run still holds goes along: the alert timers and the
# service user's manager it stopped start again at the end of the run it hands over to (started
# before it, a health check would fire on a Balance still stopped, #2190), the version it updated
# from stays the header's, and the error box knows Balance's services are stopped. Not where step 3
# did not update the tree, and not piped (no file to compare).
TAKES_OVER_AFTER_STEP_3=2286
RUNNING_INSTALLER=""
STARTED_IN=""
FETCHED_INSTALLER_RUN=""
run_the_fetched_installer() {
  local fetched="$INSTALL_DIR/install.sh"
  if [[ -z "$RUNNING_INSTALLER" || -n "$FETCHED_INSTALLER_RUN" || -n "${NOT_UPDATED:-}" ]] \
    || [[ -L "$fetched" || ! -f "$fetched" ]] || [[ "$(sha256sum <"$fetched")" == "$RUNNING_INSTALLER" ]]; then
    return 0
  fi
  if ! grep -qxF "TAKES_OVER_AFTER_STEP_3=$TAKES_OVER_AFTER_STEP_3" "$fetched"; then
    echo "The download brought an installer that does not take over a run: this one goes on (#2286)."
    return 0
  fi
  echo "The download brought a different installer: it runs now, from step 1 (#2286)."
  progress_stop
  [[ -z "$GIT_CRED_DIR" ]] || ${SUDO} rm -rf "$GIT_CRED_DIR"
  [[ -z "$ANCHOR_DIR" ]] || ${SUDO} rm -rf "$ANCHOR_DIR"
  GIT_CRED_DIR="" ANCHOR_DIR=""
  log_close
  ui_cursor show
  printf '\n  %s\n\n' "The download brought a newer installer. It runs now, from step 1."
  BALANCE_INSTALL_FETCHED=1 BALANCE_INSTALL_FROM_VERSION="$FROM_VERSION" \
    BALANCE_INSTALL_HELD="${ALERT_TIMERS[*]+${ALERT_TIMERS[*]}} $USER_MANAGER" \
    BALANCE_INSTALL_SERVICES_STOPPED="$SERVICES_STOPPED" exec_a_copy "$fetched" "$STARTED_IN" "$@"
}

# The run a run before it handed over to (run_the_fetched_installer) never hands over again, and
# takes what that one held: the units it stopped, which only these names can be, the version the
# header updates from, and whether Balance's services are stopped, which the error box reads.
take_over_from_the_run_before() {
  local unit
  STARTED_IN="$ROOT_DIR"
  if [[ -z "${BALANCE_INSTALL_FETCHED:-}" ]]; then
    return 0
  fi
  FETCHED_INSTALLER_RUN=1
  for unit in ${BALANCE_INSTALL_HELD:-}; do
    if [[ "$unit" == balance-health.timer || "$unit" == balance-backup-verify.timer ]]; then
      ALERT_TIMERS+=("$unit")
    elif [[ "$unit" =~ ^user@[0-9]+\.service$ ]]; then
      USER_MANAGER="$unit"
    fi
  done
  if [[ "${BALANCE_INSTALL_FROM_VERSION:-}" =~ ^[0-9A-Za-z.+-]+$ ]]; then
    FROM_VERSION="$BALANCE_INSTALL_FROM_VERSION"
  fi
  [[ -z "${BALANCE_INSTALL_SERVICES_STOPPED:-}" ]] || SERVICES_STOPPED=1
  unset BALANCE_INSTALL_FETCHED BALANCE_INSTALL_HELD BALANCE_INSTALL_FROM_VERSION BALANCE_INSTALL_SERVICES_STOPPED
}

# The installer runs as root, or as a user with sudo. The password, when sudo wants one, is asked
# for here, before the screen is drawn, so its prompt never lands in the middle of the steps.
require_sudo() {
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    if ! command -v sudo >/dev/null 2>&1; then
      echo "sudo is required when running as non-root user." >&2
      exit 1
    fi
    SUDO="sudo"
    sudo -v
  fi
}

# Detect an existing install up front, so the run is named, worded and logged as an update.
#
# AN INSTALLATION IS ANY ONE OF ITS MARKS (#1894): the backend's unit file where step 6 puts it,
# systemd listing that unit, or the database backend/.env names (its last DATABASE_URL line, as the
# app reads it; backend/data/balance.db when there is none; a relative path is the service's, from
# backend/). It used to be systemd alone, read through `systemctl list-unit-files | grep -q`: under
# pipefail grep leaves at the first match, systemctl, still writing, dies of SIGPIPE, and the
# pipeline is false. Measured on production on 1 October 2026, two updates in a row logged as
# install-…; on the development box 20 runs in 20. So systemd is asked for the one unit and its
# answer is read whole, and a systemctl that fails or says nothing decides nothing by itself. What
# a misreading changes is the log's name, the step names, the header's from → to line, the closing
# box, the error box's data line and the backup hint; step 3 copies the database either way.
detect_update() {
  local units db
  IS_UPDATE=true
  if ${SUDO} test -f /etc/systemd/system/balance.service; then
    return 0
  fi
  units="$(${SUDO} systemctl list-unit-files --no-legend balance.service 2>/dev/null || true)"
  if grep -q '^balance\.service' <<<"$units"; then
    return 0
  fi
  db="$(app_database "$INSTALL_DIR")"
  if [[ -n "$db" ]] && ${SUDO} test -f "$db"; then
    return 0
  fi
  IS_UPDATE=false
}

# ── The screen and the log (#1894) ─────────────────────────────────────────────
# THE OWNER'S DECISION OF 1 OCTOBER 2026, drawn by the designer the same day: six steps on screen,
# each with its mark and its time, and a closing box with the address, a QR code and the three
# lines of #1814 (the labels Settings → System uses). Everything the commands print goes to a log
# file instead: /var/log/balance/install-<YYYYMMDD-HHMMSS>.log, or update-… for an update, 0600
# root, the newest ten of each kind kept. A failure draws a box that names the step, says what
# happened, what to do, and shows the last lines of that log. `--verbose` (or BALANCE_VERBOSE=1)
# shows the commands' output on screen as well, as before.
#
# THREE SCREENS, CHOSEN BY STDOUT (fd 1), NOT STDIN: under `wget -qO- … | bash` stdin is the
# script itself. A terminal gets the steps redrawn in place, with a spinner, and the boxes; NO_COLOR
# (not empty) takes the colour away and keeps bold, dim and underline. TERM=dumb, or no terminal at
# all (CI, a file), gets one line when a step starts and one when it ends, a heartbeat line every
# half minute in between (#2084), and the boxes as plain lines: not one escape byte. A locale that is not UTF-8 gets the designer's ASCII marks, each its
# own, and no QR code. Only the eight standard colours are used, so the user's own theme decides
# what they look like, light or dark; the dot of the wordmark is the brand's tan where the terminal
# says it has truecolor, and no colour otherwise (yellow is for warnings).
LOG_DIR="/var/log/balance"
LOG_FILE=""
LOG_WRITER=""
LOG_KEEP=10
STEP_COUNT=6
CURRENT_STEP=0
RUN_STARTED=0
STEP_STARTED=0
IS_UPDATE=false
HEADER_SHOWN=""
BOARD_ROWS=0
RUN_DONE=""
INTERRUPTED=""
SERVICES_STOPPED=""
# The timers that alert, stopped with the services or installed by step 6: started at the end.
ALERT_TIMERS=()
MIGRATED=""
RESTARTED=""
SNAPSHOT_PATH=""
WIPE_REFUSED=""
FROM_VERSION=""
TO_VERSION=""
NEWEST_RELEASE=""
INSTALLED_VERSION=""
HOST_IP=""
FRONTEND_HOST=""
TLS_NAME=""
TLS_PROXIES=""
TLS_PASSKEYS=""
TLS_PASSKEY_NAME=""
usable_mb=0
RUN_FAILED=""
SPIN_UP=1
SPIN_DOWN=1
JOB_UP=1
JOB_DOWN=1
JOB_STEP=0
JOB_NAME=()
JOB_STATE=()
JOB_TIME=()
JOB_STARTED=0
JOB_RUNNING=""
L_PLAIN=""
L_STYLED=""
N_PLAIN=()
N_STYLED=()
BX_OUT=""
IT_KIND=()
IT_LABEL=()
IT_PLAIN=()
IT_STYLED=()
IT_HARD=()
IT_LW=()
HD_STYLED=()
WHATS_NEW=()
WHATS_LINK=""
WHATS_MORE=""
CHANGES_LINE=""
STEP_NAME=()
STEP_STATE=()
STEP_TIME=()
STEP_HINT=()
STEP_LAST=()
NOTE_STEP=()
NOTE_KIND=()
NOTE_TEXT=()
BOX=()
BX_P=()
BX_S=()
UI_FANCY=""
UI_LIVE=""
UI_UTF8=""
UI_COLS=80
UI_ROWS=24
S_BOLD="" S_DIM="" S_UL="" S_OFF="" C_OK="" C_FAIL="" C_WARN="" C_DOT=""

# ── The spinner and the heartbeat (#2084) ─────────────────────────────────────
# ONE HELPER FOR THE INSTALL AND THE UPDATE. scripts/apply_update.sh reads the lines between the two
# markers below from the install.sh of its own tree and runs them, so an update turns this spinner
# and says this heartbeat, never a copy of either. Hence only definitions in between: the update
# has its own `set` line, its own ERR trap and its own places to write to.
# >>> progress
PROGRESS_BEAT_EVERY=30
SPIN=()
SPIN_PID=""

fmt_duration() {
  local s="$1"
  if (( s < 60 )); then
    printf '%ds' "$s"
  elif (( s < 3600 )); then
    printf '%dm %02ds' $((s / 60)) $((s % 60))
  else
    printf '%dh %02dm' $((s / 3600)) $((s % 3600 / 60))
  fi
}

# The frames: braille dots in a UTF-8 locale, else the designer's one ASCII mark. `$1` says which;
# left out, how bash counts a character of three bytes decides.
progress_frames() {
  local probe="✓" utf8="${1-}"
  if (( $# == 0 && ${#probe} == 1 )); then
    utf8=1
  fi
  if [[ -n "$utf8" ]]; then
    SPIN=(⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏)
  else
    SPIN=("[..]")
  fi
}

# Whether stdout is a terminal a line can be drawn over.
progress_tty() {
  [[ -t 1 && -n "${TERM:-}" && "${TERM:-}" != dumb ]]
}

# Whether the run's own shell still runs: a spinner or a heartbeat speaks only while it does. A
# shell that has ended but is not yet reaped still answers `kill -0`, so its state is read instead.
progress_alive() {
  local state=""
  read -r _ _ state _ <"/proc/$$/stat" 2>/dev/null || return 1
  [[ "$state" != Z ]]
}

# `$1 <frame>` every tenth of a second (half a second for the one ASCII frame). It never writes
# after it is told to stop: the TERM trap runs between two frames. Neither the run's EXIT trap nor
# the update's ERR trap is this process's to run.
progress_spin() {
  local draw="$1" frame=0 tick=0.1
  trap - EXIT ERR
  trap 'kill %% 2>/dev/null; exit 0' TERM
  set +e
  if [[ ${#SPIN[@]} -eq 1 ]]; then
    tick=0.5
  fi
  while progress_alive; do
    "$draw" "$frame"
    frame=$((frame + 1))
    # Bash runs a TERM trap only once a foreground child has returned, so a plain sleep made every
    # stop wait it out (#2315); `wait` is cut short at once, and the trap's `kill %%` ends the sleep:
    # the job table holds it from the fork on and drops it once reaped. It holds no pipe or screen.
    sleep "$tick" >/dev/null 3>&- 4>&- &
    wait $!
  done
}

# Where nothing is redrawn: `$1 "still running (2m 30s)"` every PROGRESS_BEAT_EVERY seconds, the
# time counted from `$2` (seconds since the epoch), so a pipe, a log or a journal shows the step
# is alive between its begin and its end.
progress_beat() {
  local say="$1" started="$2" now next
  trap - EXIT ERR
  trap 'kill %% 2>/dev/null; exit 0' TERM
  set +e
  next=$((started + PROGRESS_BEAT_EVERY))
  while progress_alive; do
    printf -v now '%(%s)T' -1
    if (( now >= next )); then
      "$say" "still running ($(fmt_duration $((now - started))))"
      while (( next <= now )); do
        next=$((next + PROGRESS_BEAT_EVERY))
      done
    fi
    # As progress_spin sleeps (#2315).
    sleep 1 >/dev/null 3>&- 4>&- &
    wait $!
  done
}

# `"$@"` in a process of its own, writing to this function's stdout; its pid goes to SPIN_PID.
# Started outside the shell's jobs (from a command substitution): bash, leaving through `exit`
# with a job of its own still running, wrote "wait_for: No record of process" into the log
# (measured: 3 runs in 80). It ends itself when the shell is gone.
progress_start() {
  { SPIN_PID="$("$@" >&5 5>&- 2>/dev/null & echo $!)"; } 5>&1
}

# TERM first, between two frames; KILL when it has not gone a moment later. A TERM that arrives
# before the process has set its own trap reaches the handler it inherited and is lost (measured:
# 1 run in 60, which then drew over the box for as long as the terminal was open).
progress_stop() {
  local i
  if [[ -n "${SPIN_PID:-}" ]]; then
    kill "$SPIN_PID" 2>/dev/null || true
    for i in $(seq 1 15); do
      kill -0 "$SPIN_PID" 2>/dev/null || break
      sleep 0.02
    done
    if kill -0 "$SPIN_PID" 2>/dev/null; then
      kill -KILL "$SPIN_PID" 2>/dev/null || true
      sleep 0.02
    fi
    SPIN_PID=""
  fi
  return 0
}
# <<< progress

# What the screen can do, read once, before anything is redirected. fd 3 and 4 keep the terminal
# (or whatever stdout and stderr were): the steps' own output goes to the log from here on, and the
# screen is written to fd 3.
ui_init() {
  local size probe="✓"
  exec 3>&1 4>&2
  if progress_tty; then
    UI_FANCY=1
  fi
  # A UTF-8 locale bash itself counts in: with the name set but the locale not installed here (an
  # SSH session from a laptop brings its own), bash counts bytes and every width below would be
  # wrong, so the one UTF-8 locale every Debian and Ubuntu has stands in for it.
  case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8* | *[Uu][Tt][Ff]8*)
      if [[ ${#probe} -ne 1 && -z "${LC_ALL:-}" ]]; then
        LC_CTYPE=C.UTF-8
      fi
      if [[ ${#probe} -eq 1 ]]; then
        UI_UTF8=1
      fi
      ;;
  esac
  if [[ -n "$UI_FANCY" ]]; then
    size="$(stty size <&3 2>/dev/null || true)"
    if [[ "$size" =~ ^([0-9]+)\ ([0-9]+)$ ]] && (( BASH_REMATCH[1] > 0 && BASH_REMATCH[2] > 0 )); then
      UI_ROWS="${BASH_REMATCH[1]}"
      UI_COLS="${BASH_REMATCH[2]}"
    fi
    S_BOLD=$'\e[1m' S_DIM=$'\e[2m' S_UL=$'\e[4m' S_OFF=$'\e[0m'
    if [[ -z "${NO_COLOR:-}" ]]; then
      C_OK=$'\e[32m' C_FAIL=$'\e[31m' C_WARN=$'\e[33m'
      case "${COLORTERM:-}" in
        truecolor | 24bit) C_DOT=$'\e[38;2;177;160;127m' ;;
      esac
    fi
    # Redrawn in place only where the steps, and step 5's four jobs under it, fit on the screen
    # and nothing else prints there.
    if [[ -z "$VERBOSE" ]] && (( UI_ROWS >= 16 )); then
      UI_LIVE=1
    fi
  fi
  if [[ -n "$UI_UTF8" ]]; then
    G_OK="✓" G_FAIL="✗" G_WARN="⚠" G_TODO="·" G_GAP="  " G_SEP=" · " G_ARROW="→" G_BULLET="•" G_MORE="…"
    BOX=(╭ ─ ╮ │ ╰ ╯)
  else
    G_OK="[ok]" G_FAIL="[xx]" G_WARN="!" G_TODO="[  ]" G_GAP=" " G_SEP=" - " G_ARROW="->" G_BULLET="-" G_MORE="..."
    BOX=(+ - + "|" + +)
  fi
  progress_frames "$UI_UTF8"
}

ui_cursor() {
  if [[ -n "$UI_LIVE" ]]; then
    case "$1" in
      hide) printf '\e[?25l' >&3 ;;
      show) printf '\e[?25h' >&3 ;;
    esac
  fi
  return 0
}

ui_repeat() {
  local s="$1" n="$2" out=""
  while (( n > 0 )); do
    out+="$s"
    n=$((n - 1))
  done
  printf '%s' "$out"
}

# $1 cut at spaces into lines of at most $2 columns, one per output line. A word longer than that
# stays whole on a line of its own: an address or a path is never broken.
ui_wrap() {
  local width="$2" line="" word
  local -a words=()
  read -r -a words <<<"$1"
  for word in "${words[@]}"; do
    if [[ -z "$line" ]]; then
      line="$word"
    elif (( ${#line} + 1 + ${#word} <= width )); then
      line+=" $word"
    else
      printf '%s\n' "$line"
      line="$word"
    fi
  done
  if [[ -n "$line" ]]; then
    printf '%s\n' "$line"
  fi
  return 0
}

# The address, underlined and clickable where the terminal knows OSC 8 hyperlinks; the text is the
# address itself, so a terminal without them shows it all the same.
ui_link() {
  if [[ -n "$UI_FANCY" ]]; then
    printf '\e]8;;%s\e\\%s%s%s\e]8;;\e\\' "$1" "$S_UL" "$1" "$S_OFF"
  else
    printf '%s' "$1"
  fi
}

# The rows a line of `$1` columns takes on the screen.
ui_rows_of() {
  local width="$1"
  if (( width <= UI_COLS )); then
    printf '1'
  else
    printf '%d' $(( (width + UI_COLS - 1) / UI_COLS ))
  fi
}

# ── The log ───────────────────────────────────────────────────────────────────
# A credential in a URL is taken out of every line on its way in, by the same strip_url_credentials
# that cleans the remote, and nothing here ever prints backend/.env. That is why the error box may
# say the log holds no passwords or keys.
log_writer() {
  # Ctrl-C reaches every process of the run; the log must outlive it, to show what was stopped.
  trap - EXIT
  trap '' INT
  if [[ "${1:-}" == tee ]]; then
    strip_url_credentials | ${SUDO} tee -a "$LOG_FILE" >&3
  else
    strip_url_credentials | ${SUDO} tee -a "$LOG_FILE" >/dev/null
  fi
}

# The logs of this run's kind, newest first, beyond the newest LOG_KEEP, are removed; then this run's
# file is made (0600, the owner the installer runs as: root) and stdout and stderr go to it.
log_open() {
  local kind=install old
  if [[ "$IS_UPDATE" == true ]]; then
    kind=update
  fi
  ${SUDO} install -d -m 0700 "$LOG_DIR"
  LOG_FILE="$LOG_DIR/$kind-$(date +%Y%m%d-%H%M%S).log"
  ${SUDO} install -m 0600 /dev/null "$LOG_FILE"
  while IFS= read -r old; do
    [[ -n "$old" ]] || continue
    ${SUDO} rm -f "$old"
  done < <({ ${SUDO} find "$LOG_DIR" -maxdepth 1 -type f -name "$kind-*.log" -print 2>/dev/null || true; } \
    | sort -r | tail -n "+$((LOG_KEEP + 1))")
  if [[ -n "$VERBOSE" ]]; then
    exec > >(log_writer tee) 2>&1
  else
    exec > >(log_writer) 2>&1
  fi
  LOG_WRITER=$!
}

# Back to the screen, once everything written to the log is in it (the writer ends when the last
# writer of its pipe does; a process that kept the pipe open is not waited for longer than 5 s).
log_close() {
  local i
  [[ -n "$LOG_WRITER" ]] || return 0
  exec 1>&3 2>&4
  for i in $(seq 1 50); do
    kill -0 "$LOG_WRITER" 2>/dev/null || break
    sleep 0.1
  done
  LOG_WRITER=""
}

log_stamp() {
  date -u '+%Y-%m-%dT%H:%M:%SZ'
}

# A step's begin and end in the log, in a form an update reads back for "last time".
log_mark() {
  printf '==== [%d/%d] %s: %s\n' "$1" "$STEP_COUNT" "${STEP_NAME[$1]}" "$2"
}

# How long step $1 took on the newest earlier run that finished it, read from that run's log.
log_last_time() {
  local n="$1" log found
  while IFS= read -r log; do
    [[ -n "$log" && "$log" != "$LOG_FILE" ]] || continue
    found="$({ ${SUDO} sed -n "s|^==== \[$n/$STEP_COUNT\] .*: done in \(.*\) at .*\$|\1|p" "$log" 2>/dev/null || true; } | tail -n 1)"
    if [[ -n "$found" ]]; then
      printf '%s' "$found"
      return 0
    fi
  done < <({ ${SUDO} find "$LOG_DIR" -maxdepth 1 -type f \( -name 'install-*.log' -o -name 'update-*.log' \) \
    -printf '%T@ %p\n' 2>/dev/null || true; } | sort -rn | cut -d' ' -f2-)
  return 0
}

# ── The version, as Settings → System shows it ────────────────────────────────
# THE SAME RULES AS backend/app/core/version.py (resolve_app_version), in bash, because the header
# is drawn before there is a Python to ask: on a tag `0.3.0`, past one `0.3.0+8.g3e6b5dba5`, with
# tracked changes `.dirty` after it, and without any tag the base's major.minor and the commit
# count. `$2` names a commit (where step 3 goes, after the fetch): the version it will report.
balance_version() {
  local dir="$1" ref="${2:-}" describe version meta base count short
  if [[ -n "$ref" ]]; then
    describe="$(repo_git "$dir" describe --tags --long --match 'v[0-9]*' "$ref" 2>/dev/null || true)"
  else
    describe="$(repo_git "$dir" describe --tags --long --dirty=.dirty --match 'v[0-9]*' 2>/dev/null || true)"
  fi
  if [[ "$describe" =~ ^(.+)-([0-9]+)-g([0-9a-f]+)(\.dirty)?$ ]]; then
    version="${BASH_REMATCH[1]#v}"
    if [[ "${BASH_REMATCH[2]}" == 0 && -z "${BASH_REMATCH[4]}" ]]; then
      printf '%s\n' "$version"
      return 0
    fi
    if [[ "${BASH_REMATCH[2]}" != 0 ]]; then
      meta="$((10#${BASH_REMATCH[2]})).g${BASH_REMATCH[3]}"
    else
      meta="g${BASH_REMATCH[3]}"
    fi
    if [[ -n "${BASH_REMATCH[4]}" ]]; then
      meta+=".dirty"
    fi
    printf '%s+%s\n' "$version" "$meta"
    return 0
  fi
  base="$({ repo_git "$dir" show "${ref:-HEAD}:backend/app/core/version.py" 2>/dev/null || true; } \
    | sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' | head -n 1)"
  count="$(repo_git "$dir" rev-list --count "${ref:-HEAD}" 2>/dev/null || true)"
  if [[ -z "$count" ]]; then
    printf '%s\n' "$base"
    return 0
  fi
  version="$(printf '%s' "$base" | cut -d. -f1-2).$count"
  short="$(repo_git "$dir" rev-parse --short "${ref:-HEAD}" 2>/dev/null || true)"
  if [[ -n "$short" ]]; then
    version+="+$short"
  fi
  if [[ -z "$ref" && -n "$(repo_git "$dir" status --porcelain 2>/dev/null || true)" ]]; then
    version+=".dirty"
  fi
  printf '%s\n' "$version"
}

# The repository's page on GitHub, for the links under "What's new" and the release lookups;
# nothing for another host. An ssh origin names the same page, as apply_update.sh's release_slug reads it.
repo_web_url() {
  local url="${REPO_URL_PERSISTED%.git}"
  case "$url" in
    https://github.com/*/*) printf '%s\n' "$url" ;;
    git@github.com:*/*) printf 'https://github.com/%s\n' "${url#git@github.com:}" ;;
    ssh://git@github.com/*/*) printf 'https://github.com/%s\n' "${url#ssh://git@github.com/}" ;;
  esac
  return 0
}

# The "What's new" list at the top of a release note (docs/releases/README.md): the lines starting
# with "- " right under the line "What's new", three at most.
whats_new_lines() {
  awk 'found && /^- / { print substr($0, 3); if (++n == 3) exit; next } found { exit } /^What.s new:?$/ { found = 1 }'
}

# The header of an update: what it brings. A release shows its "What's new" and a link to it, and
# how many releases it skips; anything else, the number of commits and a link to the comparison.
whats_new() {
  local web low tag between=0
  web="$(repo_web_url)"
  if [[ "$TO_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    mapfile -t WHATS_NEW < <({ repo_git "$INSTALL_DIR" show "origin/main:docs/releases/v$TO_VERSION.md" 2>/dev/null || true; } | whats_new_lines)
    if [[ -n "$web" ]]; then
      WHATS_LINK="$web/releases/tag/v$TO_VERSION"
    fi
    low="${FROM_VERSION%%+*}"
    if [[ "$low" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      while IFS= read -r tag; do
        if [[ "$tag" != "$low" && "$tag" != "$TO_VERSION" \
          && "$(printf '%s\n%s\n' "$low" "$tag" | sort -V | head -n 1)" == "$low" \
          && "$(printf '%s\n%s\n' "$tag" "$TO_VERSION" | sort -V | head -n 1)" == "$tag" ]]; then
          between=$((between + 1))
        fi
      done < <({ repo_git "$INSTALL_DIR" tag -l 'v[0-9]*' 2>/dev/null || true; } | sed 's/^v//' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' || true)
    fi
    if (( between == 1 )); then
      WHATS_MORE="and 1 earlier release"
    elif (( between > 1 )); then
      WHATS_MORE="and $between earlier releases"
    fi
  else
    between="$(repo_git "$INSTALL_DIR" rev-list --count HEAD..origin/main 2>/dev/null || echo 0)"
    if (( between == 1 )); then
      CHANGES_LINE="1 change since $FROM_VERSION"
    elif (( between > 1 )); then
      CHANGES_LINE="$between changes since $FROM_VERSION"
    fi
    if [[ -n "$CHANGES_LINE" && -n "$web" ]]; then
      WHATS_LINK="$web/compare/$(repo_git "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null)...$(repo_git "$INSTALL_DIR" rev-parse --short origin/main 2>/dev/null)"
    fi
  fi
  return 0
}

# Whether step 3 will fetch: always into an existing /opt/balance from elsewhere; from inside it,
# only on a clean main (the rules of the step itself, #1148 and #1362).
update_would_fetch() {
  if [[ "$ROOT_DIR" != "$INSTALL_DIR" ]]; then
    return 0
  fi
  local changes
  [[ "$(repo_git "$INSTALL_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || true)" == main ]] \
    && changes="$(repo_git "$INSTALL_DIR" status --porcelain --untracked-files=no 2>/dev/null)" \
    && [[ -z "$changes" ]]
}

# FROM → TO for the header of an update: the fetch step 3 makes anyway, made first. Best effort:
# a header that cannot be filled in is never why an update stops (step 3 fetches again, and fails
# there with its own message).
versions_for_update() {
  if [[ ! -d "$INSTALL_DIR/.git" ]] || ! command -v git >/dev/null 2>&1; then
    return 0
  fi
  # A run an older installer handed over to (#2286) keeps the version that one updated from.
  [[ -n "$FROM_VERSION" ]] || FROM_VERSION="$(balance_version "$INSTALL_DIR")"
  if update_would_fetch; then
    repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL" || true
    repo_git "$INSTALL_DIR" "${GIT_CRED[@]}" fetch origin --prune || true
    repo_git "$INSTALL_DIR" remote set-url origin "$REPO_URL_PERSISTED" || true
    if repo_git "$INSTALL_DIR" rev-parse -q --verify origin/main >/dev/null 2>&1; then
      # Where step 3 will go (#2085): the newest release, or main without one.
      TO_VERSION="$(balance_version "$INSTALL_DIR" "$(install_target "$INSTALL_DIR")")"
      if [[ -n "$TO_VERSION" && "$TO_VERSION" != "$FROM_VERSION" ]]; then
        whats_new
      fi
    fi
  fi
  # THE REPOSITORY STAYS WITH ITS OWNER (#1894). Root wrote into .git above: the remote, the fetch,
  # and the index a `describe --dirty` refreshes. Once an install is hardened, `balance` owns that
  # tree and the in-app update pulls as `balance`, and an object directory or a reflog left to root
  # stops that pull. The chowns of steps 3 and 6 put the tree right, but a run that stops before
  # step 3 (the dpkg lock in step 2, a failed download, Ctrl-C) never reaches them.
  ${SUDO} chown -R --reference="$INSTALL_DIR/.git" "$INSTALL_DIR/.git" || true
  return 0
}

# The release step 3 installs, for the header of a new installation (#2237): of the three newest
# tags, the first whose release attaches this machine's dashboard, as newest_release_tag picks it.
# Else nothing, rather than a tag step 3 passes over (one still being published, a stray one).
versions_for_install() {
  local version
  if command -v git >/dev/null 2>&1 && ! follows_main; then
    while IFS= read -r version; do
      if release_published "$version"; then
        NEWEST_RELEASE="$version"
        break
      fi
    done < <({ env "${GIT_CRED_ENV[@]}" GIT_TERMINAL_PROMPT=0 timeout 20 git ls-remote --tags --refs "$REPO_URL" 'v*' 2>/dev/null || true; } \
      | sed -n 's#.*refs/tags/v##p' | { grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -rV | head -n 3)
  fi
  return 0
}

# ── The steps on screen ───────────────────────────────────────────────────────
ui_steps_init() {
  STEP_NAME=("" "Checking this computer" "Installing the tools Balance needs" "Downloading Balance" \
    "Setting up the database" "Building the dashboard" "Securing and starting Balance")
  if [[ "$IS_UPDATE" == true ]]; then
    STEP_NAME[2]="Checking the tools Balance needs"
    STEP_NAME[4]="Updating the database"
  fi
  STEP_STATE=("" pending pending pending pending pending pending)
  STEP_TIME=("" 0 0 0 0 0 0)
  STEP_HINT=("" "" "" "" "" "" "")
  STEP_LAST=("" "" "" "" "" "" "")
}

# One step's line, into L_PLAIN (to measure) and L_STYLED (to print); `$2` is the spinner's frame.
ui_step_line() {
  local n="$1" frame="${2:-0}" glyph styled_glyph name styled_name right=""
  name="${STEP_NAME[$n]}"
  styled_name="$name"
  case "${STEP_STATE[$n]}" in
    done)
      glyph="$G_OK" styled_glyph="$C_OK$G_OK$S_OFF"
      right="$(fmt_duration "${STEP_TIME[$n]}")"
      ;;
    failed)
      glyph="$G_FAIL" styled_glyph="$C_FAIL$G_FAIL$S_OFF"
      right="$(fmt_duration "${STEP_TIME[$n]}")"
      ;;
    running)
      glyph="${SPIN[$((frame % ${#SPIN[@]}))]}" styled_glyph="$glyph"
      styled_name="$S_BOLD$name$S_OFF"
      right="$(fmt_duration $(( $(date +%s) - STEP_STARTED )))"
      if [[ -n "${STEP_LAST[$n]}" ]]; then
        right+="${G_SEP}last time ${STEP_LAST[$n]}"
      fi
      ;;
    *)
      glyph="$G_TODO" styled_glyph="$S_DIM$G_TODO$S_OFF"
      styled_name="$S_DIM$name$S_OFF"
      if [[ -n "$RUN_FAILED" ]]; then
        right="not started"
      fi
      ;;
  esac
  L_PLAIN="  $glyph$G_GAP$name"
  L_STYLED="  $styled_glyph$G_GAP$styled_name"
  ui_line_right "$right"
}

# `$1` (a time) at the right of L_PLAIN and L_STYLED, dimmed, within 80 columns.
ui_line_right() {
  local right="$1" width pad
  [[ -n "$right" ]] || return 0
  width=$(( (UI_COLS < 80 ? UI_COLS : 80) - 2 ))
  pad=$(( width - ${#L_PLAIN} - ${#right} ))
  if (( pad < 2 )); then
    pad=2
  fi
  # Too narrow for the time beside the name: the name, without it.
  if (( ${#L_PLAIN} + pad + ${#right} < UI_COLS )); then
    L_PLAIN+="$(ui_repeat " " "$pad")$right"
    L_STYLED+="$(ui_repeat " " "$pad")$S_DIM$right$S_OFF"
  fi
}

# One job's line under its step (#2084), into L_PLAIN and L_STYLED; `$2` is the spinner's frame.
ui_job_line() {
  local j="$1" frame="${2:-0}" glyph styled_glyph name="${JOB_NAME[$1]}" styled_name="${JOB_NAME[$1]}" right="" indent
  indent="$(ui_repeat " " $(( 2 + ${#G_TODO} + ${#G_GAP} )))"
  case "${JOB_STATE[$j]}" in
    done)
      glyph="$G_OK" styled_glyph="$C_OK$G_OK$S_OFF"
      right="$(fmt_duration "${JOB_TIME[$j]}")"
      ;;
    failed)
      glyph="$G_FAIL" styled_glyph="$C_FAIL$G_FAIL$S_OFF"
      right="$(fmt_duration "${JOB_TIME[$j]}")"
      ;;
    running)
      glyph="${SPIN[$((frame % ${#SPIN[@]}))]}" styled_glyph="$glyph"
      right="$(fmt_duration $(( $(date +%s) - JOB_STARTED )))"
      ;;
    *)
      glyph="$G_TODO" styled_glyph="$S_DIM$G_TODO$S_OFF"
      styled_name="$S_DIM$name$S_OFF"
      ;;
  esac
  L_PLAIN="$indent$glyph$G_GAP$name"
  L_STYLED="$indent$styled_glyph$G_GAP$styled_name"
  ui_line_right "$right"
}

# The lines under step $1 (its notes, and its hint while it runs), into the arrays N_PLAIN/N_STYLED.
ui_step_notes() {
  local n="$1" i indent text first line width
  local -a wrapped
  if [[ -n "$UI_LIVE" ]]; then
    indent="$(ui_repeat " " $(( 2 + ${#G_TODO} + ${#G_GAP} )))"
  else
    indent="$(ui_repeat " " $(( 4 + ${#STEP_COUNT} * 2 )))"
  fi
  N_PLAIN=()
  N_STYLED=()
  for i in "${!NOTE_STEP[@]}" hint; do
    if [[ "$i" == hint ]]; then
      [[ "${STEP_STATE[$n]}" == running && -n "${STEP_HINT[$n]}" ]] || continue
      text="${STEP_HINT[$n]}"
    else
      [[ "${NOTE_STEP[$i]}" == "$n" ]] || continue
      text="${NOTE_TEXT[$i]}"
    fi
    # In a terminal a note is cut at its spaces to the screen's width, so a path in it stays whole.
    width=100000
    if [[ -n "$UI_FANCY" ]]; then
      width=$(( (UI_COLS < 80 ? UI_COLS : 80) - ${#indent} - 1 ))
    fi
    if [[ "$i" != hint && "${NOTE_KIND[$i]}" == warn ]]; then
      mapfile -t wrapped < <(ui_wrap "$text" $((width - ${#G_WARN} - 1)))
      first=1
      for line in "${wrapped[@]}"; do
        if [[ -n "$first" ]]; then
          N_PLAIN+=("$indent$G_WARN $line")
          N_STYLED+=("$indent$C_WARN$G_WARN$S_OFF $line")
          first=""
        else
          N_PLAIN+=("$indent$(ui_repeat " " $((${#G_WARN} + 1)))$line")
          N_STYLED+=("${N_PLAIN[-1]}")
        fi
      done
    else
      mapfile -t wrapped < <(ui_wrap "$text" "$width")
      for line in "${wrapped[@]}"; do
        N_PLAIN+=("$indent$line")
        N_STYLED+=("$indent$line")
      done
    fi
  done
}

# All six steps, and the jobs of the one that has them, drawn over the previous drawing. Records
# where the running step's line and its running job's are, for the spinner: SPIN_UP and JOB_UP rows
# above the cursor, which then sits on the row after the last line.
ui_board() {
  local n i j out="" rows=0 step_at=0 step_rows=1 job_at=0 job_rows=1 line_rows
  if (( BOARD_ROWS > 0 )); then
    out+=$'\e['"$BOARD_ROWS"'A'
  fi
  out+=$'\r\e[J'
  for n in $(seq 1 "$STEP_COUNT"); do
    ui_step_line "$n"
    line_rows="$(ui_rows_of "${#L_PLAIN}")"
    out+="$L_STYLED"$'\n'
    if [[ "${STEP_STATE[$n]}" == running ]]; then
      step_at="$rows" step_rows="$line_rows"
    fi
    rows=$((rows + line_rows))
    if [[ "$n" == "$JOB_STEP" ]]; then
      for j in "${!JOB_NAME[@]}"; do
        ui_job_line "$j"
        line_rows="$(ui_rows_of "${#L_PLAIN}")"
        out+="$L_STYLED"$'\n'
        if [[ "$j" == "$JOB_RUNNING" ]]; then
          job_at="$rows" job_rows="$line_rows"
        fi
        rows=$((rows + line_rows))
      done
    fi
    ui_step_notes "$n"
    for i in "${!N_PLAIN[@]}"; do
      out+="${N_STYLED[$i]}"$'\n'
      rows=$((rows + $(ui_rows_of "${#N_PLAIN[$i]}")))
    done
  done
  printf '%s' "$out" >&3
  BOARD_ROWS="$rows"
  SPIN_UP=$((rows - step_at))
  SPIN_DOWN=$((rows - step_at - step_rows + 1))
  JOB_UP=$((rows - job_at))
  JOB_DOWN=$((rows - job_at - job_rows + 1))
}

# A frame of the spinner: the running step's line, and its running job's, over their places.
ui_spin_frame() {
  local out
  ui_step_line "$CURRENT_STEP" "$1"
  printf -v out '\e[%dA\r\e[K%s\e[%dB\r' "$SPIN_UP" "$L_STYLED" "$SPIN_DOWN"
  if [[ -n "$JOB_RUNNING" ]]; then
    ui_job_line "$JOB_RUNNING" "$1"
    printf -v out '%s\e[%dA\r\e[K%s\e[%dB\r' "$out" "$JOB_UP" "$L_STYLED" "$JOB_DOWN"
  fi
  printf '%s' "$out"
}

# A heartbeat of the line form: on the screen, and in the log (where --verbose's screen is too).
ui_beat() {
  local line="[$CURRENT_STEP/$STEP_COUNT] ${STEP_NAME[$CURRENT_STEP]} $G_MORE $1"
  printf '%s\n' "$line"
  if [[ -z "$VERBOSE" ]]; then
    printf '%s\n' "$line" >&3
  fi
}

# A step that does several long things names them first (step 5, #2084): each is a line of its own
# under the step, with its spinner and its time, or without a terminal a line when it ends. The
# first begins at once.
ui_jobs() {
  local name
  JOB_STEP="$CURRENT_STEP"
  JOB_NAME=("$@")
  JOB_STATE=()
  JOB_TIME=()
  JOB_RUNNING=""
  for name in "$@"; do
    JOB_STATE+=(pending)
    JOB_TIME+=(0)
  done
  ui_job "$1"
}

# Job `$1` of that list begins, and the one before it is done.
ui_job() {
  local j
  ui_job_end done
  for j in "${!JOB_NAME[@]}"; do
    if [[ "${JOB_NAME[$j]}" == "$1" ]]; then
      JOB_STATE[j]=running
      JOB_RUNNING="$j"
      JOB_STARTED="$(date +%s)"
    fi
  done
  if [[ -n "$UI_LIVE" ]]; then
    progress_stop
    ui_board
    progress_start progress_spin ui_spin_frame >&3
  fi
}

# The running job ends: `done`, or `failed` when the step stops in it.
ui_job_end() {
  local j="$JOB_RUNNING" outcome=done
  [[ -n "$j" ]] || return 0
  JOB_STATE[j]="$1"
  JOB_TIME[j]=$(( $(date +%s) - JOB_STARTED ))
  JOB_RUNNING=""
  if [[ -z "$UI_LIVE" && -z "$VERBOSE" ]]; then
    if [[ "$1" != done ]]; then
      outcome=stopped
    fi
    printf '%s%s: %s (%s)\n' "$(ui_repeat " " $(( 4 + ${#STEP_COUNT} * 2 )))" "${JOB_NAME[$j]}" "$outcome" \
      "$(fmt_duration "${JOB_TIME[$j]}")" >&3
  fi
}

# The header: the wordmark and the version, then what happens on which machine, and for an update
# what it brings. Drawn once, when step 1 has read all of that (the fetch included, so FROM → TO is
# there from the start).
ui_header() {
  local ind="" gap=" " version="" styled_version os="" width=100000 host cpus mem line part item
  local -a parts=() wrapped=()
  [[ -z "$HEADER_SHOWN" ]] || return 0
  HEADER_SHOWN=1
  HD_STYLED=()
  if [[ -n "$UI_FANCY" ]]; then
    ind="  "
    gap="  "
    width=$(( (UI_COLS < 80 ? UI_COLS : 80) - 1 ))
    HD_STYLED+=("")
  fi
  if [[ "$IS_UPDATE" == true ]]; then
    version="$FROM_VERSION"
    if [[ -n "$TO_VERSION" && "$TO_VERSION" != "$FROM_VERSION" ]]; then
      version="${FROM_VERSION:+$FROM_VERSION $G_ARROW }$TO_VERSION"
    fi
  else
    version="$NEWEST_RELEASE"
  fi
  styled_version=""
  if [[ -n "$version" ]]; then
    styled_version="$gap$S_DIM$version$S_OFF"
  fi
  HD_STYLED+=("$ind$S_BOLD""balance$C_DOT.$S_OFF$styled_version")
  if [[ -f /etc/os-release ]]; then
    # shellcheck disable=SC1091
    os="$(. /etc/os-release && printf '%s %s' "${ID^}" "${VERSION_ID:-}")"
  fi
  host="$(hostname -s 2>/dev/null || hostname 2>/dev/null || true)"
  cpus="$(nproc 2>/dev/null || echo 1)"
  if [[ "$IS_UPDATE" == true ]]; then
    parts+=("Updating on $host")
  else
    parts+=("Installing on $host")
  fi
  if [[ -n "${os% }" ]]; then
    parts+=("${os% }")
  fi
  parts+=("$cpus CPU$( ((cpus == 1)) || echo s)")
  # Its own variable, not a `$(…)` written into `parts`: the STOP guard reads a substitution a
  # variable holds again wherever arithmetic names it, 112 of its 1200 readings here (#2349).
  mem="$(awk '/^MemTotal:/{printf "%.1f", $2 / 1048576}' /proc/meminfo 2>/dev/null)"
  parts+=("$mem GB memory")
  # One line, cut between its parts where the screen is narrower.
  line=""
  for part in "${parts[@]}"; do
    if [[ -z "$line" ]]; then
      line="$part"
    elif (( ${#ind} + ${#line} + ${#G_SEP} + ${#part} <= width )); then
      line+="$G_SEP$part"
    else
      HD_STYLED+=("$ind$line")
      line="$part"
    fi
  done
  HD_STYLED+=("$ind$line")
  if [[ "$IS_UPDATE" == true && -n "$TO_VERSION" && "$TO_VERSION" == "$FROM_VERSION" ]]; then
    hd_prose "$ind" "Already on $TO_VERSION; this run repairs the installation." "$width"
  fi
  if (( ${#WHATS_NEW[@]} > 0 )) || [[ -n "$CHANGES_LINE" || -n "$WHATS_LINK" ]]; then
    HD_STYLED+=("")
    if (( ${#WHATS_NEW[@]} > 0 )); then
      HD_STYLED+=("${ind}What's new")
      for item in "${WHATS_NEW[@]}"; do
        mapfile -t wrapped < <(ui_wrap "$item" $((width - ${#ind} - ${#G_BULLET} - 1)))
        HD_STYLED+=("$ind$G_BULLET ${wrapped[0]}")
        for line in "${wrapped[@]:1}"; do
          HD_STYLED+=("$ind$(ui_repeat " " $((${#G_BULLET} + 1)))$line")
        done
      done
    fi
    if [[ -n "$CHANGES_LINE" ]]; then
      hd_prose "$ind" "$CHANGES_LINE:" "$width"
      if [[ -n "$WHATS_LINK" ]]; then
        HD_STYLED+=("$ind$(ui_link "$WHATS_LINK")")
      fi
    elif [[ -n "$WHATS_LINK" ]]; then
      # The link whole, after its label when both fit on one line.
      if (( ${#ind} + 13 + ${#WHATS_LINK} <= width )); then
        HD_STYLED+=("${ind}All changes: $(ui_link "$WHATS_LINK")")
        line="${ind}All changes: $WHATS_LINK"
      else
        HD_STYLED+=("${ind}All changes:" "$ind$(ui_link "$WHATS_LINK")")
        line="$ind$WHATS_LINK"
      fi
      if [[ -n "$WHATS_MORE" ]]; then
        if (( ${#line} + 1 + ${#WHATS_MORE} <= width )); then
          HD_STYLED[-1]+=" $WHATS_MORE"
        else
          HD_STYLED+=("$ind$WHATS_MORE")
        fi
      fi
    fi
  fi
  HD_STYLED+=("")
  if (( BOARD_ROWS > 0 )); then
    printf '\e[%dA\r\e[J' "$BOARD_ROWS" >&3
    BOARD_ROWS=0
  fi
  # With --verbose the screen is also the log's, written by another process: the header goes the
  # same way, so it lands after the output of step 1 rather than somewhere inside it.
  if [[ -n "$VERBOSE" && -n "$LOG_WRITER" ]]; then
    printf '%s\n' "${HD_STYLED[@]}"
  else
    printf '%s\n' "${HD_STYLED[@]}" >&3
  fi
}

# A sentence of the header, cut at its spaces to the screen's width.
hd_prose() {
  local line
  local -a wrapped=()
  mapfile -t wrapped < <(ui_wrap "$2" $(($3 - ${#1})))
  for line in "${wrapped[@]}"; do
    HD_STYLED+=("$1$line")
  done
}

# A step's line in the line form (no terminal, TERM=dumb, or a terminal too short to redraw).
ui_line() {
  printf '[%d/%d] %s%s\n' "$1" "$STEP_COUNT" "${STEP_NAME[$1]}" "$2" >&3
}

ui_line_notes() {
  local i
  ui_step_notes "$1"
  for i in "${!N_PLAIN[@]}"; do
    if [[ "${STEP_STATE[$1]}" != running ]]; then
      printf '%s\n' "$( [[ -n "$UI_FANCY" ]] && printf '%s' "${N_STYLED[$i]}" || printf '%s' "${N_PLAIN[$i]}")" >&3
    fi
  done
}

ui_step_begin() {
  local n="$1"
  STEP_STATE[n]=running
  if [[ "$n" == 5 ]]; then
    if [[ "$IS_UPDATE" != true ]]; then
      STEP_HINT[5]="The longest step. Nothing to do but wait."
    elif (( usable_mb < 2800 )); then
      STEP_HINT[5]="Balance is paused to free memory for the build."
    else
      STEP_HINT[5]="Balance may not respond until the update is done."
    fi
  fi
  if [[ "$IS_UPDATE" == true ]]; then
    STEP_LAST[n]="$(log_last_time "$n")"
  fi
  if [[ -n "$UI_LIVE" ]]; then
    ui_board
    progress_start progress_spin ui_spin_frame >&3
  else
    if [[ -z "$VERBOSE" && "$n" != 1 ]]; then
      ui_line "$n" " ..."
    fi
    progress_start progress_beat ui_beat "$STEP_STARTED"
  fi
}

ui_step_end() {
  local n="$1"
  progress_stop
  ui_job_end done
  if [[ "$n" == 1 ]]; then
    ui_header
  fi
  if [[ -n "$UI_LIVE" ]]; then
    ui_board
  elif [[ -n "$VERBOSE" ]]; then
    ui_step_notes "$n"
    if (( ${#N_PLAIN[@]} > 0 )); then
      printf '%s\n' "${N_PLAIN[@]}"
    fi
  else
    if [[ "$n" == 1 ]]; then
      ui_line 1 " ..."
    fi
    if [[ "${STEP_STATE[$n]}" == done ]]; then
      ui_line "$n" ": done ($(fmt_duration "${STEP_TIME[$n]}"))"
    else
      ui_line "$n" ": stopped ($(fmt_duration "${STEP_TIME[$n]}"))"
    fi
    ui_line_notes "$n"
  fi
}

run_step() {
  local n="$1" fn="$2"
  CURRENT_STEP="$n"
  if [[ "$n" != 1 ]]; then
    STEP_STARTED="$(date +%s)"
  fi
  log_mark "$n" "started at $(log_stamp)"
  ui_step_begin "$n"
  "$fn"
  STEP_TIME[n]=$(( $(date +%s) - STEP_STARTED ))
  STEP_STATE[n]=done
  log_mark "$n" "done in $(fmt_duration "${STEP_TIME[$n]}") at $(log_stamp)"
  ui_step_end "$n"
}

# ── The boxes ─────────────────────────────────────────────────────────────────
# A box is built from items: `blank`; `text` (prose, wrapped to the width); `hard` (an address, a
# path or a command: never wrapped; when it does not fit, the box gives way); `cut` (a log line:
# shortened to fit); `head` (a dimmed section label); `kv` (a dimmed label, its value beside it).
it_reset() {
  IT_KIND=()
  IT_LABEL=()
  IT_PLAIN=()
  IT_STYLED=()
  IT_HARD=()
  IT_LW=()
}

# it_add <kind> <label> <plain> [<styled>] [<hard: 1>] [<label width>]
it_add() {
  IT_KIND+=("$1")
  IT_LABEL+=("$2")
  IT_PLAIN+=("$3")
  IT_STYLED+=("${4:-$3}")
  IT_HARD+=("${5:-}")
  IT_LW+=("${6:-}")
}

bx_row() {
  BX_P+=("$1")
  BX_S+=("${2:-$1}")
}

# The items as rows of at most $1 columns, with labels $2 wide, into BX_P/BX_S. Fails when an
# address, a path or a command does not fit whole.
it_rows() {
  local cw="$1" lw="$2" i kind label label_s plain styled hard pad line first stripped
  local -a wrapped
  for i in "${!IT_KIND[@]}"; do
    kind="${IT_KIND[$i]}" label="${IT_LABEL[$i]}" plain="${IT_PLAIN[$i]}" styled="${IT_STYLED[$i]}" hard="${IT_HARD[$i]}"
    lw="${IT_LW[$i]:-$2}"
    case "$kind" in
      blank)
        bx_row ""
        ;;
      head)
        bx_row "$plain" "$S_DIM$plain$S_OFF"
        ;;
      text)
        if (( ${#plain} <= cw )); then
          bx_row "$plain" "$styled"
        else
          mapfile -t wrapped < <(ui_wrap "$plain" "$cw")
          for line in "${wrapped[@]}"; do
            (( ${#line} <= cw )) || return 1
            bx_row "$line"
          done
        fi
        ;;
      hard)
        if (( ${#plain} > cw )); then
          stripped="${plain#"${plain%%[! ]*}"}"
          (( ${#stripped} <= cw )) || return 1
          bx_row "$stripped" "${styled#"${styled%%[! ]*}"}"
        else
          bx_row "$plain" "$styled"
        fi
        ;;
      cut)
        if (( ${#plain} > cw )); then
          plain="${plain:0:$((cw - ${#G_MORE}))}$G_MORE"
        fi
        bx_row "$plain"
        ;;
      kv)
        pad="$(ui_repeat " " $((lw - ${#label})))"
        if [[ -n "$label" ]]; then
          label_s="$S_DIM$label$S_OFF"
        else
          label_s=""
        fi
        if [[ -n "$hard" ]]; then
          if (( lw + ${#plain} <= cw )); then
            bx_row "$label$pad$plain" "$label_s$pad$styled"
          elif (( ${#plain} <= cw )); then
            bx_row "$label" "$label_s"
            if (( 2 + ${#plain} <= cw )); then
              bx_row "  $plain" "  $styled"
            else
              bx_row "$plain" "$styled"
            fi
          else
            return 1
          fi
        else
          if (( lw + ${#plain} <= cw )); then
            bx_row "$label$pad$plain" "$label_s$pad$styled"
          else
            mapfile -t wrapped < <(ui_wrap "$plain" $((cw - lw)))
            first=1
            for line in "${wrapped[@]}"; do
              (( lw + ${#line} <= cw )) || return 1
              if [[ -n "$first" ]]; then
                bx_row "$label$pad$line" "$label_s$pad$line"
                first=""
              else
                bx_row "$(ui_repeat " " "$lw")$line"
              fi
            done
          fi
        fi
        ;;
    esac
  done
  return 0
}

# The rows in BX_P/BX_S in a frame $1 wide, with the title and, in the top edge, $right. Fails when
# the title does not fit.
bx_frame() {
  local w="$1" title="$2" right="$3" head tail fill i pad out
  head="${BOX[0]}${BOX[1]} $title "
  if [[ -n "$right" ]]; then
    tail=" $right ${BOX[1]}${BOX[2]}"
  else
    tail="${BOX[2]}"
  fi
  fill=$(( w - ${#head} - ${#tail} ))
  (( fill >= 1 )) || return 1
  out="${BOX[0]}${BOX[1]} $S_BOLD$title$S_OFF $(ui_repeat "${BOX[1]}" "$fill")"
  if [[ -n "$right" ]]; then
    out+=" $S_DIM$right$S_OFF ${BOX[1]}${BOX[2]}"
  else
    out+="${BOX[2]}"
  fi
  out+=$'\n'
  for i in "${!BX_P[@]}"; do
    pad=$(( w - 4 - ${#BX_P[$i]} ))
    out+="${BOX[3]}  ${BX_S[$i]}$(ui_repeat " " "$pad")${BOX[3]}"$'\n'
  done
  out+="${BOX[4]}$(ui_repeat "${BOX[1]}" $((w - 2)))${BOX[5]}"$'\n'
  BX_OUT="$out"
}

# The same items without a frame: one item per line, labels in a column, values whole. The form
# for no terminal, and for a terminal too narrow for the box: there a sentence is cut at its spaces
# to the width, and an address, a path or a command goes on a line of its own, from the left edge
# when it needs to, so it is never broken.
it_lines() {
  local title="$1" right="$2" i kind label plain styled out lw=19 width line first ind
  local -a wrapped
  width=100000
  if [[ -n "$UI_FANCY" ]]; then
    width=$(( UI_COLS < 80 ? UI_COLS : 80 ))
  fi
  out="$S_BOLD$title$S_OFF${right:+ ($right)}"$'\n'
  for i in "${!IT_KIND[@]}"; do
    kind="${IT_KIND[$i]}" label="${IT_LABEL[$i]}" plain="${IT_PLAIN[$i]}" styled="${IT_STYLED[$i]}"
    case "$kind" in
      blank) ;;
      head) out+="  $S_DIM$plain$S_OFF"$'\n' ;;
      text)
        mapfile -t wrapped < <(ui_wrap "$plain" $((width - 2)))
        for line in "${wrapped[@]}"; do
          out+="  $line"$'\n'
        done
        ;;
      hard | cut)
        if (( 2 + ${#plain} > width )); then
          out+="${styled#"${styled%%[! ]*}"}"$'\n'
        else
          out+="  $styled"$'\n'
        fi
        ;;
      kv)
        ind="  $(ui_repeat " " "$lw")"
        if [[ -n "$label" ]]; then
          label="  $S_DIM$label$S_OFF$(ui_repeat " " $((lw - ${#label})))"
        else
          label="$ind"
        fi
        if (( ${#ind} + ${#plain} <= width )); then
          out+="$label$styled"$'\n'
        elif [[ -n "${IT_HARD[$i]}" ]]; then
          out+="${label%"${label##*[! ]}"}"$'\n'
          if (( 2 + ${#plain} <= width )); then
            out+="  $styled"$'\n'
          else
            out+="$styled"$'\n'
          fi
        else
          mapfile -t wrapped < <(ui_wrap "$plain" $((width - ${#ind})))
          first=1
          for line in "${wrapped[@]}"; do
            if [[ -n "$first" ]]; then
              out+="$label$line"$'\n'
              first=""
            else
              out+="$ind$line"$'\n'
            fi
          done
        fi
        ;;
    esac
  done
  BX_OUT="$out"
}

# ── The closing box ───────────────────────────────────────────────────────────
# What the box says, read off the box once step 6 is done. The three lines of #1814 carry the
# labels Settings → System uses (settings.system.reach, https, passkeyName in en.json) and the short
# form of its values: "This installation", without the certificate's name and expiry date. The
# address is the certificate's name with its own HTTPS, WEBAUTHN_ORIGIN behind a proxy (or, without
# one, a sentence and the LAN address to check with), and http://<ip>:3000 without TLS.
box_facts() {
  local origin rp count
  INSTALLED_VERSION="${INSTALLED_VERSION:-$FROM_VERSION}"
  BOX_TIME="$(fmt_duration $(( $(date +%s) - RUN_STARTED )))"
  if [[ -n "${NOT_UPDATED:-}" ]]; then
    BOX_TITLE="Balance is rebuilt, not updated"
  elif [[ "$IS_UPDATE" == true && -n "$FROM_VERSION" && "$FROM_VERSION" != "$INSTALLED_VERSION" ]]; then
    BOX_TITLE="Balance is updated: $FROM_VERSION $G_ARROW $INSTALLED_VERSION"
  elif [[ "$IS_UPDATE" == true ]]; then
    BOX_TITLE="Balance${INSTALLED_VERSION:+ $INSTALLED_VERSION} is repaired"
  else
    BOX_TITLE="Balance${INSTALLED_VERSION:+ $INSTALLED_VERSION} is installed"
  fi
  origin="$(env_last WEBAUTHN_ORIGIN)"
  rp="$(env_last WEBAUTHN_RP_ID)"
  BOX_URL="" BOX_CHECK="" BOX_CERT=""
  if [[ -n "$TLS_PROXIES" ]]; then
    BOX_REACH="Through a proxy at ${TLS_PROXIES// /, }"
    BOX_URL="$origin"
    if [[ -z "$origin" ]]; then
      BOX_CHECK="http://${HOST_IP:-$FRONTEND_HOST}:$FRONTEND_PORT"
    fi
  else
    BOX_REACH="Directly"
    BOX_CERT=1
    if [[ -n "$TLS_NAME" ]]; then
      BOX_URL="https://$TLS_NAME:$FRONTEND_PORT"
    elif [[ -n "${BALANCE_FRONTEND_HOST:-}" ]]; then
      # The host the operator named goes before the first address of `hostname -I` (#2043).
      BOX_URL="http://$FRONTEND_HOST:$FRONTEND_PORT"
    else
      BOX_URL="http://${HOST_IP:-$FRONTEND_HOST}:$FRONTEND_PORT"
    fi
  fi
  if [[ -n "$(env_last TLS_CERT_FILE)" ]]; then
    BOX_HTTPS="This installation"
  elif [[ -n "$TLS_PROXIES" ]]; then
    BOX_HTTPS="The proxy"
  else
    BOX_HTTPS="Nobody: plain HTTP"
  fi
  BOX_PASSKEY="${rp:-Derived from the address you come in on}"
  BOX_PASSKEY_MORE=""
  if [[ "$IS_UPDATE" == true ]]; then
    count="$TLS_PASSKEYS"
    if [[ -z "$count" ]]; then
      count="$(passkeys_on_record 2>/dev/null || true)"
    fi
    if [[ "$TLS_PASSKEY_NAME" == "set to"* ]]; then
      BOX_PASSKEY_MORE="set now"
    elif [[ "$TLS_PASSKEY_NAME" == "emptied"* ]]; then
      BOX_PASSKEY_MORE="emptied now"
    else
      BOX_PASSKEY_MORE="unchanged"
    fi
    if [[ "$count" == 0 ]]; then
      BOX_PASSKEY_MORE+="${G_SEP}no passkeys yet"
    elif [[ "$count" == 1 ]]; then
      BOX_PASSKEY_MORE+="${G_SEP}1 passkey"
    elif [[ "$count" =~ ^[0-9]+$ ]]; then
      BOX_PASSKEY_MORE+="${G_SEP}$count passkeys"
    fi
    BOX_NEXT="Refresh Balance in your browser. Nothing else to do."
  else
    BOX_NEXT="Open the address and create your account."
  fi
  if [[ -n "${NOT_UPDATED:-}" ]]; then
    BOX_NEXT="Read the warning under step 3, then run the same command again."
  fi
}

# The right-hand column beside the QR code (or the top of the box without one).
final_items_top() {
  local qr="$1"
  if [[ -n "$BOX_URL" ]]; then
    it_add text "" "Open Balance"
    it_add hard "" "$BOX_URL" "$(ui_link "$BOX_URL")"
    if [[ -n "$qr" ]]; then
      it_add text "" "Scan the code to open it on your phone."
    fi
  else
    it_add text "" "Open Balance at the address of your proxy$( [[ "$IS_UPDATE" == true ]] && echo ", as before")."
    it_add hard "" "On this network, for a check: $BOX_CHECK" "On this network, for a check: $(ui_link "$BOX_CHECK")"
  fi
  it_add blank "" ""
  it_add kv "How you reach it" "$BOX_REACH"
  it_add kv "Who does HTTPS" "$BOX_HTTPS"
  it_add kv "Passkey name" "$BOX_PASSKEY"
  if [[ -n "$BOX_PASSKEY_MORE" ]]; then
    it_add kv "" "$BOX_PASSKEY_MORE"
  fi
}

final_items_bottom() {
  it_add blank "" ""
  it_add kv "Next" "$BOX_NEXT" "" "" 6
  if [[ -n "$BOX_CERT" ]]; then
    it_add blank "" ""
    it_add text "" "Want a trusted certificate? Put Balance behind a reverse proxy:"
    it_add hard "" "docs/self-hosting/expose.md"
  fi
  it_add blank "" ""
  it_add kv "Log" "$LOG_FILE" "" 1 6
}

# THE BOX IS AT MOST 80 COLUMNS AND 24 ROWS, so the smallest common terminal shows it whole. The QR
# code (of the address, for a phone) comes only in a terminal at least that large, in UTF-8, with
# qrencode, an address, and room for all of it; half a QR code is worse than none. Narrower than
# 80 columns the box is as wide as the terminal; where a path or an address still does not fit, the
# frame goes too, and the lines follow the form without a terminal (the designer's answer of
# 1 October 2026, and the narrow case as the issue writes it, still to be confirmed with her).
ui_final() {
  local w qr_lines=() qr_w=0 line n i
  w=$(( UI_COLS < 80 ? UI_COLS : 80 ))
  if [[ -n "$UI_FANCY" ]]; then
    if (( UI_COLS >= 80 && UI_ROWS >= 24 )) && [[ -n "$UI_UTF8" && -n "$BOX_URL" ]] && command -v qrencode >/dev/null 2>&1; then
      mapfile -t qr_lines < <(qrencode -t UTF8 -m 2 -o - "$BOX_URL" 2>/dev/null || true)
      for line in "${qr_lines[@]}"; do
        (( ${#line} > qr_w )) && qr_w=${#line}
      done
      if (( ${#qr_lines[@]} > 0 )); then
        it_reset
        final_items_top 1
        BX_P=()
        BX_S=()
        if it_rows $((w - 5 - qr_w - 2)) 18; then
          local -a right_p=("${BX_P[@]}") right_s=("${BX_S[@]}")
          BX_P=()
          BX_S=()
          n=$(( ${#qr_lines[@]} > ${#right_p[@]} ? ${#qr_lines[@]} : ${#right_p[@]} ))
          for ((i = 0; i < n; i++)); do
            line="${qr_lines[$i]:-}"
            line+="$(ui_repeat " " $((qr_w - ${#line} + 2)))"
            bx_row "$line${right_p[$i]:-}" "$line${right_s[$i]:-}"
          done
          it_reset
          final_items_bottom
          if it_rows $((w - 5)) 6 && (( ${#BX_P[@]} + 2 <= 24 )) && bx_frame "$w" "$BOX_TITLE" "$BOX_TIME"; then
            printf '\n%s' "$BX_OUT" >&3
            return 0
          fi
        fi
      fi
    fi
    it_reset
    it_add blank "" ""
    final_items_top ""
    final_items_bottom
    BX_P=()
    BX_S=()
    if it_rows $((w - 5)) 18 && bx_frame "$w" "$BOX_TITLE" "$BOX_TIME"; then
      printf '\n%s' "$BX_OUT" >&3
      return 0
    fi
  fi
  it_reset
  final_items_lines
  it_lines "$BOX_TITLE" "$BOX_TIME"
  printf '\n%s' "$BX_OUT" >&3
}

# The closing summary without a frame (mockup 5): the same facts, one per line.
final_items_lines() {
  if [[ -n "$BOX_URL" ]]; then
    it_add kv "Open Balance" "$BOX_URL" "$(ui_link "$BOX_URL")" 1
  else
    it_add kv "Open Balance" "At the address of your proxy$( [[ "$IS_UPDATE" == true ]] && echo ", as before")"
    it_add kv "For a check" "$BOX_CHECK" "$(ui_link "$BOX_CHECK")" 1
  fi
  it_add kv "How you reach it" "$BOX_REACH"
  it_add kv "Who does HTTPS" "$BOX_HTTPS"
  it_add kv "Passkey name" "$BOX_PASSKEY${BOX_PASSKEY_MORE:+, ${BOX_PASSKEY_MORE//$G_SEP/, }}"
  it_add kv "Next" "$BOX_NEXT"
  if [[ -n "$BOX_CERT" ]]; then
    it_add text "" "Want a trusted certificate? Put Balance behind a reverse proxy:"
    it_add hard "" "docs/self-hosting/expose.md"
  fi
  it_add kv "Log" "$LOG_FILE" "" 1
}

# ── The error box ─────────────────────────────────────────────────────────────
# Fixed parts in a fixed order: what happened, in plain words; whether the data is safe; whether
# Balance runs; numbered commands that paste as they are; the last 8 lines of the log; its path.
# The installer knows the step it was in, whether it stopped the services, whether the migrations
# ran, and the copy of the database step 3 made. Known failures get a text of their own; anything
# else is "Step N stopped (exit code X)".
ERR_WHAT=""
ERR_LINES=()

# The log of the step that stopped, from its "started" line on.
log_of_step() {
  ${SUDO} awk -v mark="==== [$CURRENT_STEP/$STEP_COUNT] " 'index($0, mark) == 1 && /: started at / { buf = "" } { buf = buf $0 "\n" } END { printf "%s", buf }' "$LOG_FILE" 2>/dev/null || true
}

# A log line as the screen can show it: the last of its carriage-return frames, no escapes, no
# control characters, tabs as spaces, and ASCII outside a UTF-8 locale.
log_clean() {
  sed -e 's/.*\r//' -e 's/\x1b\[[0-9;?]*[A-Za-z]//g' -e 's/\x1b\][^\x07]*\x07//g' -e 's/\t/  /g' \
    | tr -d '\000-\010\013-\037\177' \
    | if [[ -n "$UI_UTF8" ]]; then cat; else LC_ALL=C tr -c '\040-\176\n' '?'; fi
}

err_do() {
  it_add text "" "$1"
}

err_cmd() {
  it_add hard "" "$1"
}

ui_error_items() {
  local code="$1" text="" first rest
  if [[ -n "$LOG_FILE" ]]; then
    text="$(log_of_step)"
  fi
  it_reset
  it_add blank "" ""
  local -a todo=()
  if [[ -n "$INTERRUPTED" ]]; then
    ERR_WHAT="Stopped by you."
    todo=(text "1. Run the same command again to finish the run.")
  elif [[ "$CURRENT_STEP" == 3 && "$text" == *"stops here (#1362)"* ]]; then
    first="$(grep -m 1 'NOT UPDATING (' <<<"$text" | sed 's/^[^N]*//')"
    rest="$(sed -n '/NOT UPDATING (/,$p' <<<"$text" | tail -n +2 | grep -v '^==== \[' | sed 's/^[[:space:]]*//' | paste -sd ' ' -)"
    ERR_WHAT="$first"
    todo=(text "$rest")
  elif [[ -n "$WIPE_REFUSED" ]]; then
    ERR_WHAT="There is already a database in $INSTALL_DIR, so this run stopped instead of installing over it."
    todo=(text "1. Back the database up and move $INSTALL_DIR aside, then run the same command again. Upgrading an install from an older version is described in:"
      hard "     docs/self-hosting/backup-and-recovery.md")
  elif [[ "$CURRENT_STEP" == 5 && ( "$code" == 137 || "$text" == *SIGKILL* || "$text" == *"heap out of memory"* ) ]]; then
    ERR_WHAT="This computer ran out of memory while building the dashboard, and the system stopped the build."
    todo=(text "1. Add 2 GB of swap, then run the same command again:"
      hard "     sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile \\"
      hard "       && sudo mkswap /swapfile && sudo swapon /swapfile")
    if [[ -n "$NEWEST_RELEASE$TO_VERSION" ]]; then
      local release="${NEWEST_RELEASE:-${TO_VERSION%%+*}}"
      todo+=(text "2. Or skip the build and use a ready-made dashboard. It goes in only once the GitHub CLI checks who built it, so install that and log it in first, then run:"
        hard "     gh auth login"
        hard "     wget -qO- https://meetbalance.app/install.sh \\"
        hard "       | BALANCE_PREBUILT_FRONTEND=$release bash")
    fi
  elif [[ "$text" == *"No space left on device"* ]]; then
    ERR_WHAT="The disk is full."
    todo=(text "1. Make room (Balance needs about 8 GB free), then run the same command again. What is free:"
      hard "     df -h / /opt /var")
  elif [[ "$text" == *"Could not get lock /var/lib/dpkg"* ]]; then
    ERR_WHAT="Something else is installing software on this computer right now, often its automatic updates."
    todo=(text "1. Wait a few minutes, then run the same command again.")
  elif [[ "$CURRENT_STEP" -le 3 && ( "$text" == *"Could not resolve"* || "$text" == *"unable to access"* || "$text" == *"Temporary failure resolving"* ) ]]; then
    ERR_WHAT="This computer could not reach GitHub or the package server."
    todo=(text "1. Check that this computer is online, then run the same command again.")
  elif [[ "$CURRENT_STEP" == 6 && "$text" == *"is in use by another program"* ]]; then
    ERR_WHAT="Another program uses port $FRONTEND_PORT, where the dashboard answers."
    todo=(text "1. See which program it is, stop it, then run the same command again:"
      hard "     sudo ss -ltnp 'sport = :$FRONTEND_PORT'")
  elif [[ "$CURRENT_STEP" == 6 && "$text" == *"Backend health check failed"* ]]; then
    ERR_WHAT="Balance does not start."
    todo=(text "1. Read why in its journal, fix that, then run the same command again:"
      hard "     ${SUDO:+$SUDO }journalctl -u balance.service -n 200 --no-pager")
  else
    ERR_WHAT="Step $CURRENT_STEP stopped (exit code $code)."
    todo=(text "1. Read the last lines of the log below. When the cause is fixed, run the same command again.")
  fi
  it_add kv "What happened" "$ERR_WHAT"
  # "None yet" and "Untouched" only where they are true: a run the wipe guard stopped found a
  # database and left it alone, and an update that migrated with no copy made first changed it.
  if [[ -n "$SNAPSHOT_PATH" ]]; then
    it_add kv "Your data" "Safe. A copy from before this update is at:"
    it_add hard "" "  $SNAPSHOT_PATH"
  elif [[ -n "$WIPE_REFUSED" ]]; then
    it_add kv "Your data" "Untouched. This run changed nothing in $INSTALL_DIR."
  elif [[ "$IS_UPDATE" != true ]]; then
    it_add kv "Your data" "None yet: this is a new installation."
  elif [[ -n "$MIGRATED" ]]; then
    it_add kv "Your data" "Moved to the new version by this run. No copy was made first."
  else
    it_add kv "Your data" "Untouched."
  fi
  if [[ -n "$RESTARTED" ]]; then
    it_add kv "Balance now" "Restarted on the new version, but not answering."
  elif [[ -n "$WIPE_REFUSED" ]]; then
    it_add kv "Balance now" "As it was before this run."
  elif [[ "$IS_UPDATE" != true ]]; then
    it_add kv "Balance now" "Not installed yet."
  elif [[ -n "$SERVICES_STOPPED" ]]; then
    it_add kv "Balance now" "Stopped for the update. It starts again when a run completes."
  elif [[ -n "$MIGRATED" ]]; then
    it_add kv "Balance now" "Still running the version from before, on a database already moved to the new one. Run the same command again to finish."
  else
    it_add kv "Balance now" "Still running the version from before this run."
  fi
  it_add blank "" ""
  it_add head "" "What you can do"
  local j
  for ((j = 0; j < ${#todo[@]}; j += 2)); do
    it_add "${todo[$j]}" "" "${todo[$((j + 1))]}"
  done
  if [[ -n "$LOG_FILE" ]]; then
    it_add blank "" ""
    it_add head "" "Last lines of the log"
    mapfile -t ERR_LINES < <(log_of_step | log_clean | grep -v '^[[:space:]]*$' | grep -v '^==== \[' | tail -n 8)
    for first in "${ERR_LINES[@]}"; do
      it_add cut "" "  $first"
    done
    it_add blank "" ""
    it_add kv "Full log" "$LOG_FILE" "" 1 10
    it_add kv "" "Attach it when you ask for help: it holds no passwords or keys." "" "" 10
  fi
}

ui_error() {
  local code="$1" w title
  title="Stopped at step $CURRENT_STEP of $STEP_COUNT: ${STEP_NAME[$CURRENT_STEP]}"
  ui_header
  if [[ -n "$UI_LIVE" ]]; then
    ui_board
  elif [[ -z "$VERBOSE" ]]; then
    if [[ "$CURRENT_STEP" == 1 ]]; then
      ui_line 1 " ..."
    fi
    ui_line "$CURRENT_STEP" ": stopped ($(fmt_duration "${STEP_TIME[$CURRENT_STEP]}"))"
  fi
  ui_error_items "$code"
  if [[ -n "$UI_FANCY" ]]; then
    w=$(( UI_COLS < 80 ? UI_COLS : 80 ))
    BX_P=()
    BX_S=()
    if it_rows $((w - 5)) 15 && bx_frame "$w" "$title" ""; then
      printf '\n%s' "$BX_OUT" >&3
      return 0
    fi
  fi
  it_lines "$title" ""
  printf '\n%s' "$BX_OUT" >&3
}

on_interrupt() {
  INTERRUPTED=1
  exit 130
}

# Every way out of the run but its end: a command that failed (errexit), an `exit 1` of a step, or
# Ctrl-C. The step that was running is marked, the log is closed, and the box says what happened.
on_exit() {
  local code=$? now
  # Bash also runs this trap in a process of the run's own (the spinner, the log's writer) that a
  # signal ends before it has cleared it: only the run itself draws a box.
  if [[ "$BASHPID" != "$$" ]]; then
    exit "$code"
  fi
  trap - EXIT INT TERM
  set +e
  progress_stop
  [[ -z "$GIT_CRED_DIR" ]] || ${SUDO} rm -rf "$GIT_CRED_DIR"
  if [[ ${#ALERT_TIMERS[@]} -gt 0 ]]; then
    ${SUDO} systemctl start "${ALERT_TIMERS[@]}" 2>/dev/null
  fi
  if [[ -n "$USER_MANAGER" ]]; then
    ${SUDO} systemctl start "$USER_MANAGER" 2>/dev/null
  fi
  if [[ -n "$ANCHOR_DIR" ]]; then
    ${SUDO} rm -rf "$ANCHOR_DIR"
  fi
  if [[ -n "$RUN_DONE" ]]; then
    ui_cursor show
    return 0
  fi
  if [[ "$code" == 0 ]]; then
    code=1
  fi
  now="$(date +%s)"
  RUN_FAILED=1
  if (( CURRENT_STEP >= 1 )); then
    STEP_STATE[CURRENT_STEP]=failed
    STEP_TIME[CURRENT_STEP]=$(( now - STEP_STARTED ))
    ui_job_end failed
  fi
  if [[ -n "$LOG_WRITER" ]]; then
    log_close
    log_mark "$CURRENT_STEP" "stopped (exit code $code) after $(fmt_duration "${STEP_TIME[$CURRENT_STEP]}") at $(log_stamp)" \
      | ${SUDO} tee -a "$LOG_FILE" >/dev/null
  fi
  ui_error "$code"
  ui_cursor show
  exit "$code"
}

main() {
  run_from_a_copy "$@"
  ui_init
  RUN_STARTED="$(date +%s)"
  STEP_STARTED="$RUN_STARTED"
  CURRENT_STEP=1
  trap on_exit EXIT
  trap on_interrupt INT TERM
  ui_steps_init
  require_sudo
  ui_cursor hide
  detect_update
  ui_steps_init
  log_open
  run_step 1 step_check
  run_step 2 step_tools
  run_step 3 step_download
  run_the_fetched_installer "$@"
  run_step 4 step_database
  run_step 5 step_build
  run_step 6 step_start
  RUN_DONE=1
  log_close
  box_facts
  ui_final
  ui_cursor show
}

main "$@"
