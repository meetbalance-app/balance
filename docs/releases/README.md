# Release notes, written by hand

`v<version>.md` in this directory is the opening text of the GitHub Release for the tag
`v<version>`: the release workflow puts it above the list of commits git-cliff generates
(`scripts/cap_release_notes.py`), so it is what a reader meets first, and its first 1000 characters
are what the in-app updater shows. One is required before every tag: what the release is, and what
an operator must do, if anything. The release workflow refuses a tag without it, or with an empty
file, in its first step, before anything is built, and `make release` refuses before it tags
(#2161). A pre-release tag (`v0.3.0-rc.1`) without a file of its own shows the file of the release it
rehearses. The installer and the update take a tag for a release only while `main` carries its file
here (#2221): never delete one, or the installations pass that release over. Write each paragraph on one line: the updater keeps every line break and shows the first
five lines. How a release is cut is in
[releases-and-versioning.md](../self-hosting/releases-and-versioning.md).

**Every note opens with "What's new" (#1894):** the line `What's new`, then at most three lines
starting with a dash and a space, each a plain sentence of at most 74 characters, then a blank line and the rest.
Re-running the installer on an installation shows that list at the top of its screen when it
updates to that release, with a link to the release; the in-app updater's first five lines are the
same list. `backend/tests/test_installer_screen.py` holds every `v*.md` here to it.
Because the list follows its line with no blank line between, as the installer reads it, a note
ends with `<!-- markdownlint-configure-file { "MD032": false } -->`.
