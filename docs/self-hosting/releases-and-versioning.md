# Releases & versioning

How Balance is versioned, what a tagged release contains, and how release notes are produced —
including the honest current state: **`v0.3.0` was the first tagged release**, and since #2085 an
update goes to the newest release and deploys that release's ready-made bundles
([updating.md](updating.md)); only the development box still tracks `main`.

## The version string

A running install reports a version git derives, in the manner of `git describe`
(`backend/app/core/version.py`). **The nearest release tag is the source of truth**: only a tag
named `v` and a digit counts, and whatever the checkout adds to it goes after a `+`, as build
metadata.

| The checkout is | The version reads | For example |
|---|---|---|
| exactly on a tag, nothing edited | the tag | `0.3.0` |
| past a tag | the tag, then the commits since it and the commit | `0.3.0+7.gade5093` |
| on a tag, with local edits | the tag, then the commit and `dirty` | `0.3.0+gade5093.dirty` |
| before any tag | `MAJOR.MINOR` of the shipped base, the commit count, the commit | `0.3.1198+1a92fc7d` |

Past a tag with local edits the metadata ends in `.dirty` too, and so does the pre-tag shape. You
see the version in Settings → System, in `/health` on the box, and (shortened) in the header's
account menu. Without a git checkout (a source tarball) the shipped base is shown instead:
`APP_VERSION` in the same file, which is not a setting. It used to be read from `backend/.env`,
which no update rewrites, so bumping it reached the repository and not one running box; installs
made before 5 September 2026 still carry a dead `APP_VERSION=` line in their `.env`, and nothing
reads it.

Two consequences worth internalising:

- **Build metadata never counts in a comparison.** The in-app update check compares the latest
  release tag with the running version by semver, and semver ignores everything after `+`: an
  install seven commits past `v0.3.0` reads as `0.3.0`, so `v0.3.1` outranks it and is offered.
- **Before the first tag the patch field is the commit count**, already over a thousand, so a
  tag below it compares *older*: an install still on the pre-tag shape is offered no `v0.3.x`
  release. The first update that reaches a tag fetches it (a fetch brings the tags of the commits
  it brings), and from then on the install reports the tag's shape and the check works.
  The release commit bumps `APP_VERSION` to the version it tags, so an install without git
  reports the release it runs.

## What a tagged release does

Pushing a `v*` tag runs the release workflow, which:

1. builds the frontend once per architecture, each on a GitHub-hosted runner of that architecture
   (x64 and arm64, #2085: the bundle carries the native image module of the machine that built
   it), and packs it as `balance-frontend-<version>-linux-x64.tar.gz` and `-linux-arm64.tar.gz`,
   each with a `.sha256` beside it; and builds the landing page once (static files that fit every
   machine, prerendered, with no analytics values) as `balance-landing-<version>.tar.gz`, with
   its `.sha256`,
2. checks each dashboard's checksum on a runner of its architecture with no repository and no
   `node_modules`, unpacks the tarball there, loads its native image module and requires it to
   serve a page, the files that page names and a proxied `/api` request (the route that installs
   it is in [install.md](install.md)),
3. generates CycloneDX **SBOMs** for the backend, frontend and landing page (production
   dependencies only),
4. generates the release notes from the Conventional-Commit history (git-cliff) for that tag,
   under the hand-written notes for it in `docs/releases/` ([below](#release-notes)),
5. reads the release text and every file the release will attach with the publication check
   (`scripts/check_public_tree.py --release-files`), the files inside the tarballs too: no path
   into the private tree, no internal name, no IBAN that is not an example, no database (#1990);
   each bundle is named on its own, so a release missing one does not publish, and
6. publishes the GitHub Release with the three tarballs, their `.sha256` files and the SBOMs
   attached, under a Sigstore **build-provenance attestation** over the SBOMs and the tarballs.

Only the publishing job holds a write token. The jobs before it run `npm ci`, a build, `npx` and
`pip install` (code from outside this repository) with a token that can only read, and the
publishing job runs no package manager and no build: pinned actions, and two shell lines over the
files they hand it.
`scripts/check_workflow_hardening.py` holds every workflow to that split, to read-only permissions at
its top, to `pip install` from hash-pinned requirement files, to one pinned `uv`
version (the one `install.sh` installs, too), and to an order the first tag can pass: no job downloads an artefact that neither an
earlier step of that job nor a job it waits for has uploaded (an upload named after a matrix
value, `frontend-bundle-${{ matrix.arch }}`, counts once per value). It runs in the preflight and in CI. The install script refuses a bundle without a matching
`.sha256`; for a bundle it downloads from a release it also verifies the attestation, and without
the GitHub CLI, logged in, refuses it, so the release is built from source ([install.md](install.md)).

The release body starts with the hand-written notes and then the change list, on purpose: the
in-app updater shows the first 1000 characters of it, so what an operator must know comes first.
Pre-release tags (anything containing
`-`) are marked pre-release and are invisible to the in-app update check, which only looks at
the latest full release, and the updater never moves to one: it takes the newest `vX.Y.Z` tag on
`main` whose release attaches the machine's dashboard, the release the check offers, and deploys
that dashboard and the release's landing page (#2085). A tag whose workflow is still running, or
failed to publish, is passed over until its release carries the bundles.

The workflow has run: it published `v0.3.0`, the first tag. A pre-release tag is the dry run: `v0.3.0-rc.1` runs every job and publishes a
pre-release the update check never reads, with the release's hand-written notes unless the
pre-release has a file of its own. Delete that release and its tag before the real one,
or git-cliff starts the first release's notes from it. An install on the update channel `main`
that updates while the tag exists keeps it, and reports `0.3.0-rc.1` plus the commits past it as
its version until it updates past `v0.3.0`.

**A dry run without pushing a tag** (#1990): run the workflow by hand, under Actions → Release →
Run workflow, with a test tag that does not exist yet (`v0.3.1-rc.0`, say). The run makes that tag
on its runner and never pushes it, so git-cliff reads the commits since the last real tag, and it
runs every job but the publishing one: the bundles and their checks on clean machines, the SBOMs,
the notes and the publication check. Its `release-files` artefact holds the release text it would have
published; nothing is attached, because nothing is published. It needs the hand-written notes of
the release it rehearses (`v0.3.1.md` for `v0.3.1-rc.0`), as the real run does (#2161).

## Release notes

There is **no maintained `CHANGELOG.md`** in the repository — progress lives in the commit
history and in per-release **GitHub Release notes**. When a `v*` tag is pushed, the release
workflow generates those notes for the tag from
[Conventional Commit](https://www.conventionalcommits.org) messages with
[git-cliff](https://git-cliff.org) (config: `cliff.toml`), which means:

- Every commit appears, as one line, its subject (#2161), except the automated dependency bumps (`chore(deps)`, which
  Dependabot opens and merges by itself) and a release's own preparation commit. A subject
  that is not a conventional type — this repo writes `area: sentence` — lands under
  "Other". Measured with the pinned git-cliff 2.10.1 on 24 September 2026: 1,064 of 1,119
  commits, and the 55 left out were all dependency bumps.
- Entries are grouped (Features, Bug Fixes, Documentation, …); commits marked breaking
  (`type!:` or a `BREAKING CHANGE` footer) carry an automatic `[**breaking**]` marker, so a
  change that needs operator action is visible at the top of the release — read those before
  updating ([updating.md](updating.md) says the same).

**Above the list goes a text written by hand** (#1791): `docs/releases/v<version>.md` for the
tag being released — what the release is, and what an operator must do, if anything. One is
required for every release ([docs/releases/](../releases/README.md)): the workflow refuses a tag
without it, or with an empty file, in its first step, before anything is built, and `make release`
refuses before it tags (#2161). A pre-release tag without a file of its own shows the one of the
release it rehearses.

The hand-written notes and the generated list make the release body, up to GitHub's limit of
125,000 characters on a release text. The first tag had no tag before it, so its notes held the
whole history, over 1 MB: `scripts/cap_release_notes.py` keeps whole lines from the top of the
list and ends the body with a line saying the list stops there (#1366). The body is all the notes
a release carries. A full notes file was attached beside it until #1990: the first tag's held the
whole history, old commit trailers included, and no check read it. The in-app updater shows the first 1000 characters, so anything
an operator must act on belongs in the hand-written notes, and in a breaking-marked commit
subject. Nothing is written back into a repo file — the release is the artifact.

**Cutting a release.** The release commit bumps `APP_VERSION` in `backend/app/core/version.py`
to the new version and adds its notes; `make release` then tags `v<APP_VERSION>` and pushes the
tag (`make release V=0.3.0-rc.1` names another).

## Release cadence — honestly

Changes land on `main` continuously; installations update from release to release (#2085, the
owner's decision of 5 October 2026), each release with the ready-made bundles above, so nothing is
built on the box and a fix reaches an install with the next release. Each release's notes are the
guide to it. The development box follows `main` instead, on the
[update channel `main`](updating.md#the-update-channel-main).

## Before a release, on every box

```bash
bash scripts/check_installed_units.sh
```

**The systemd units a box RUNS and the units this repo SHIPS are two copies of one authority, and
nothing else compares them.** `install_units()` in `scripts/migrate_to_hardened_service.sh` copies
all three verbatim — no `sed`, no `envsubst` — so any difference is drift and never a filled-in
template, and `identical` is the right test. A drifted unit keeps running until the next restart,
and then the box runs something nobody wrote down.

Deliberately **not** a preflight stage: a self-hoster who edits their own unit is doing something
legitimate, and a gate that turned their machine red on every push would be wrong about their
install and would teach them to skip the gate. It answers a question about one box, on request.

Run it on each box before tagging. Measured on the development box, 2026-08-23: three identical, four not
installed there, none drifted.

The same class already bit one directory over — the pre-push hook installed in `.git/hooks/` ran
the quick tier for a day while the versioned copy every other machine gets still named the full
one (#467). The tiers are words here and not flags on purpose: `check_push_gate_claims.py` cannot
tell a claim from a recollection, so a sentence that quotes a flag is read as claiming it.
`scripts/check_installed_hooks_match.py` covers that one, and it IS a preflight stage, because
there the two copies are supposed to be identical everywhere.

## Further reading

- [updating.md](updating.md) — how updates are applied, and what to read first
- [../../CONTRIBUTING.md](../../CONTRIBUTING.md) — the commit conventions the release notes are
  built from
