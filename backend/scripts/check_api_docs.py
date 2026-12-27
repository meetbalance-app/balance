from __future__ import annotations

"""Enforce API documentation quality on the OpenAPI surface.

This gate guarantees that the public API is **complete, documented, English-only
and provided with examples** — and keeps it that way before every push.

Rules enforced (see CLAUDE.md §4 / §12):

  1. English-only — no Dutch (or other non-English) text in any ``summary``,
     ``description``, ``title`` or ``example``/``examples`` value. Uses a curated
     denylist of unambiguous Dutch tokens (``DUTCH_TOKENS`` below).
  2. Every operation has a non-empty ``summary`` *and* ``description``.
  3. Every component schema (our own, not framework-generated) has a non-empty
     ``description``.
  4. Every object schema has a model-level ``example`` (or ``examples``).
  5. Every property of every schema has a ``description`` (a bare ``$ref``
     property delegates its description to the referenced schema and is exempt).

Two modes:

  * ``--snapshot`` (default) — validate the committed ``openapi.snapshot.json``.
    This is the authoritative preflight gate (also checks operations).
  * ``--models app.schemas.account`` — import a module and validate every
    Pydantic ``BaseModel`` defined in it (schema + property + example rules).
    Fast, file-local feedback while remediating; does not touch the snapshot.

Usage:
  uv run python scripts/check_api_docs.py
  uv run python scripts/check_api_docs.py --models app.schemas.account
"""

import argparse
import importlib
import inspect
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# Schemas that FastAPI / Pydantic generate automatically and we cannot annotate.
FRAMEWORK_SCHEMA = re.compile(r"^Body_|^HTTPValidationError$|^ValidationError$")

#: Operations whose 200 answer is JSON with NO schema — the documented exceptions to "every JSON
#: route carries a Pydantic model" (config-and-conventions.md): a stream, a file, a binary. Named,
#: because five Enable Banking routes sat among them for months with a bare `JSONResponse` and the
#: snapshot said `{}` for each (#1030). A new entry here is a decision, never a way to pass.
JSON_WITHOUT_MODEL_ALLOWED: dict[str, str] = {
    "POST /api/v1/assistant/chat/stream": "a server-sent event stream",
    "GET /api/v1/dashboard/export/csv": "a CSV file",
    "GET /api/v1/reports/archive/{archive_id}/download": "the archived PDF",
    "POST /api/v1/reports/export": "the report PDF",
    "POST /api/v1/reports/export.xlsx": "the report workbook",
    "GET /api/v1/system/export/data": "the sealed backup archive",
    "GET /api/v1/system/logpack": "the log ZIP",
}

# Unambiguous Dutch tokens. Each is either not an English word at all, or its
# Dutch spelling differs from the English one (e.g. "categorie" vs "category").
# Ambiguous tokens that are also valid English (met, de, in, of, per, via, is,
# data) are intentionally excluded to avoid false positives.
DUTCH_TOKENS = frozenset(
    {
        "het", "een", "niet", "geen", "voor", "naar", "wordt", "worden",
        "zonder", "binnen", "eigen", "saldo", "rekening", "rekeningen",
        "betaalrekening", "spaarrekening", "gezamenlijk", "maand", "maanden",
        "jaar", "jaaroverzicht", "gebruiker", "wachtwoord", "mislukt",
        "ongeldig", "verwijder", "verwijderen", "handmatige", "handmatig",
        "wijziging", "wijzigingen", "gevolgd", "afdwingen", "melding",
        "signaal", "categorie", "categorieen", "uitsplitsing", "tussenstap",
        "vereist", "afgeleide", "bestand", "gevonden", "gebruikt", "opnieuw",
        "alleen", "tussen", "ook", "selectie", "geimporteerde",
        "draait", "gebruiken", "incompatibel", "backup-bestand",
        # Added with #1560, when the gate first read the tests: the Dutch that the list above let
        # through, measured on the tree. None of them is an English word.
        "moet", "zijn", "deze", "dezelfde", "heeft", "altijd", "nooit", "omdat", "wanneer",
        "zodat", "kunnen", "hebben",
    }
)

_WORD_RE = re.compile(r"[a-zà-ÿ][a-zà-ÿ'-]*", re.IGNORECASE)


def _find_dutch(text: str) -> set[str]:
    """Return the set of denylisted Dutch tokens found in *text*."""
    normalized = (
        text.replace("ë", "e").replace("é", "e").replace("ï", "i").replace("é", "e")
    )
    return {w for w in (m.group(0).lower() for m in _WORD_RE.finditer(normalized)) if w in DUTCH_TOKENS}


def _walk_doc_strings(node: Any, path: str) -> Iterable[tuple[str, str]]:
    """Yield (json-path, text) for every doc-bearing string in *node*."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("summary", "description", "title") and isinstance(value, str):
                yield f"{path}.{key}", value
            elif key in ("example", "examples"):
                yield from _walk_examples(value, f"{path}.{key}")
            elif key in ("enum", "pattern", "format", "const", "$ref", "default"):
                continue
            else:
                yield from _walk_doc_strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _walk_doc_strings(item, f"{path}[{i}]")


def _walk_examples(node: Any, path: str) -> Iterable[tuple[str, str]]:
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_examples(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_examples(v, f"{path}[{i}]")


def _property_is_documented(prop: dict[str, Any]) -> bool:
    if "description" in prop and str(prop.get("description", "")).strip():
        return True
    # A bare $ref delegates its description to the referenced schema.
    return set(prop.keys()) <= {"$ref"}


def _is_object_schema(schema: dict[str, Any]) -> bool:
    if "enum" in schema:
        return False
    return schema.get("type") == "object" or "properties" in schema


def _check_schema(name: str, schema: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not str(schema.get("description", "")).strip():
        errors.append(f"schema `{name}` is missing a description")
    if _is_object_schema(schema):
        if "example" not in schema and "examples" not in schema:
            errors.append(f"schema `{name}` is missing a model-level example")
        for prop_name, prop in (schema.get("properties") or {}).items():
            if isinstance(prop, dict) and not _property_is_documented(prop):
                errors.append(f"schema `{name}`: property `{prop_name}` is missing a description")
    return errors


def _check_english(scope: str, node: Any) -> list[str]:
    errors: list[str] = []
    for json_path, text in _walk_doc_strings(node, scope):
        found = _find_dutch(text)
        if found:
            snippet = text.strip().replace("\n", " ")[:80]
            errors.append(f"non-English text at {json_path} (tokens: {', '.join(sorted(found))}): \"{snippet}\"")
    return errors


def check_snapshot(snapshot_path: Path) -> list[str]:
    schema = json.loads(snapshot_path.read_text(encoding="utf-8"))
    errors: list[str] = []

    for path, methods in schema.get("paths", {}).items():
        if not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            label = f"{method.upper()} {path}"
            if not str(op.get("summary", "")).strip():
                errors.append(f"operation `{label}` is missing a summary")
            if not str(op.get("description", "")).strip():
                errors.append(f"operation `{label}` is missing a description")
            ok = op.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {})
            if "schema" in ok and ok["schema"] == {} and label not in JSON_WITHOUT_MODEL_ALLOWED:
                errors.append(
                    f"operation `{label}` answers JSON with no schema — give it a response_model, or "
                    "name it in JSON_WITHOUT_MODEL_ALLOWED with the reason it is a stream or a file"
                )

    for name, comp in schema.get("components", {}).get("schemas", {}).items():
        if FRAMEWORK_SCHEMA.match(name):
            continue
        errors.extend(_check_schema(name, comp))

    errors.extend(_check_english("openapi", schema))
    return errors


# A quoted span, in every quote style either language uses. Dutch INSIDE one of these is a
# CITATION; Dutch outside one is prose. An apostrophe INSIDE a word (`the inspector's`, `menu's`)
# neither opens nor closes a single-quoted span: paired with the next one, it read everything
# between them as quoted -- prose hidden, or a citation read inside out.
_QUOTED = re.compile(r'"[^"]*"|(?<![A-Za-zÀ-ÿ])\'[^\']*\'(?![A-Za-zÀ-ÿ])|`[^`]*`|“[^”]*”|«[^»]*»')


def _comment_blocks(text: str, suffix: str) -> list[tuple[int, str]]:
    """Return ``(first_line, joined_text)`` for every comment BLOCK in the file.

    Per BLOCK rather than per line, and that is the whole reason this helper exists: a cited
    sentence routinely wraps across two lines, so a line-wise scan sees an unterminated quote
    and reports the half without quotes as prose. Measured on the frontend, that mistake turned
    14 real findings into 77.
    """
    blocks: list[tuple[int, str]] = []
    buf: list[str] = []
    start = 0
    in_block = False
    py = suffix == ".py"
    hashed = py or suffix == ".sh"  # a shell comment is a Python comment without the docstring
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if in_block:
            buf.append(line)
            closed = (
                stripped.endswith('"""') or stripped.endswith("'''") if py else "*/" in line
            )
            if closed:
                blocks.append((start, "\n".join(buf)))
                buf, in_block = [], False
            continue
        if hashed:
            if py and (stripped.startswith('"""') or stripped.startswith("'''")):
                if len(stripped) > 5 and (stripped.endswith('"""') or stripped.endswith("'''")):
                    blocks.append((i, line))
                else:
                    in_block, buf, start = True, [line], i
            elif stripped.startswith("#"):
                blocks.append((i, line))
            continue
        # A block comment may OPEN mid-line -- `}} /* … ` on a JSX prop is the common shape,
        # and it may run on for several lines. Anchoring on "starts the line" missed those and
        # then judged their continuation lines as code.
        if "/*" in line and "*/" not in line[line.index("/*") :]:
            in_block, buf, start = True, [line], i
        elif (
            "/*" in line  # opens and closes on this line
            or stripped.startswith("//")
            or stripped.startswith("*")  # continuation of a block already closed above
        ):
            blocks.append((i, line))
    # Merge runs of consecutive single-line comments so a citation split over `//` lines is one
    # block, for the same reason as above.
    merged: list[tuple[int, str]] = []
    for start_line, body in blocks:
        if merged:
            prev_start, prev_body = merged[-1]
            if start_line == prev_start + prev_body.count("\n") + 1:
                merged[-1] = (prev_start, prev_body + "\n" + body)
                continue
        merged.append((start_line, body))
    return merged


#: What a package manager or a build wrote under a root the gate reads (`landing/node_modules`,
#: `landing/dist`): not this repository's source.
_NOT_OURS = frozenset({"node_modules", "dist"})

# A comment that FOLLOWS code on its line: ` # ` in Python and shell, ` //` elsewhere. The space in
# front is what keeps the `//` of a URL and the `#` of a colour out of it.
_TRAILING_HASH = re.compile(r"\s#\s(.*)$")
_TRAILING_SLASH = re.compile(r"\s//\s?(.*)$")


def _is_test_file(src: Path) -> bool:
    name = src.name
    return ".test." in name or ".spec." in name or name.startswith("test_") or name == "conftest.py"


def _judge_comment(src: Path, start_line: int, body: str) -> str | None:
    """The finding for one comment block, or None when it is English or a quotation in context."""
    # `allow-dutch` marks load-bearing Dutch DATA (bank statement/CSV field names matched
    # verbatim against ASPSP exports). Keep the marker comment explaining why.
    if "allow-dutch" in body:
        return None
    # A docstring's own delimiters are not quotation marks: left in, the third `"` of the
    # opening `"""` pairs with the first real quote and every span after it is read inside out.
    outside = _QUOTED.sub(" ", body.replace('"""', " ").replace("'''", " "))
    found = _find_dutch(outside)
    if found:
        return (
            f"Dutch PROSE in {src}:{start_line} (tokens: {', '.join(sorted(found))}): "
            f'"{body.strip()[:80]}" '
            "-- a quotation may stay Dutch; the sentence around it may not."
        )
    if _find_dutch(body):
        english = [
            w
            for w in re.findall(r"[A-Za-z][A-Za-z-]+", outside)
            if len(w) > 2 and w.lower() not in DUTCH_TOKENS
        ]
        if len(english) < 4:
            return (
                f"Dutch QUOTATION with no context in {src}:{start_line}: "
                f'"{body.strip()[:80]}" '
                "-- say in English what it is a quotation OF."
            )
    return None


def check_source(root: Path, *, comments_only: bool = False) -> list[str]:
    """Scan source for Dutch PROSE. A Dutch QUOTATION inside English prose is allowed.

    THE RULE AND WHY IT HAS TWO HALVES (owner ruling, 2026-08-04). "All source is English"
    exists so that an outsider can read the reasoning. Dutch prose shuts them out, which is the
    thing being prevented. A Dutch QUOTATION does the opposite: several decisions in this
    codebase were settled by the designer's exact wording, and paraphrasing it turns evidence
    into "what the translator thought she meant". So:

      - Dutch OUTSIDE a quoted span, in a comment  -> fail. That is prose.
      - Dutch INSIDE a quoted span, with English prose around it in the block -> allowed.
      - A quoted Dutch sentence with no English around it -> fail. A citation with no context is
        prose wearing quotation marks; the reader still cannot follow it.
      - Dutch anywhere in CODE (outside comments) -> fail. That is either a hardcoded UI string,
        which belongs in the message files, or a Dutch identifier.

    WHAT THIS CANNOT DO, said plainly because a gate that hides its reach goes blind: it cannot
    verify that a quotation IS a quotation. It checks that the sentence around it is English --
    which is what the rule protects -- not that the words inside were ever said by anyone. A
    developer set on writing Dutch prose inside quotation marks can still do it; the reviewer is
    the backstop for that, not this file.

    COMMENTS ONLY, for test files anywhere and for every file under ``comments_only`` (#1560, the
    owner's decision of 25 September 2026: all comments are English, tests included). The CODE
    rule exists because Dutch in a component is a missing message key, and outside the app's own
    source there is no message file: a test's Dutch is DATA -- account names, statement fields,
    locale fixtures that mirror what a Dutch bank actually sends -- and so is a script's token
    list, the designer's copy a harness compares and the landing's locale text. A comment after
    the code on its line is read as a comment there, the code before it as data -- and a ` # ` or
    ` //` inside a string on such a line reads as a comment too; `allow-dutch` on the line is the
    way out.

    This file's own CODE is the denylist, so only its comments are read.
    """
    if not root.exists():
        return [f"source root {root} does not exist -- nothing was read"]
    errors: list[str] = []
    self_path = Path(__file__).resolve()
    if root.is_file():
        candidates = [root]
    else:
        candidates = sorted(
            p
            for ext in ("*.py", "*.sh", "*.ts", "*.tsx", "*.mjs", "*.js", "*.css")
            for p in root.rglob(ext)
            # `is_file()` passes over a link whose target is not there (`landing/public/install.sh`
            # points at the root installer); reading it stopped the whole run on a traceback.
            if p.is_file() and not _NOT_OURS.intersection(p.relative_to(root).parts)
        )
    for src in candidates:
        read_code = not (comments_only or _is_test_file(src) or src.resolve() == self_path)
        trailing = _TRAILING_HASH if src.suffix in (".py", ".sh") else _TRAILING_SLASH
        text = src.read_text(encoding="utf-8")
        comment_lines: set[int] = set()

        for start_line, body in _comment_blocks(text, src.suffix):
            for offset in range(body.count("\n") + 1):
                comment_lines.add(start_line + offset)
            error = _judge_comment(src, start_line, body)
            if error:
                errors.append(error)

        for lineno, line in enumerate(text.splitlines(), 1):
            if lineno in comment_lines or "allow-dutch" in line:
                continue
            if not read_code:
                after = trailing.search(line)
                error = _judge_comment(src, lineno, after.group(1)) if after else None
                if error:
                    errors.append(error)
                continue
            # A block comment that does NOT start the line is still a comment -- `}} /* … */` on
            # a JSX prop is the common shape. Strip those before judging the line as code, or the
            # citation rule stops applying the moment a comment moves right.
            found = _find_dutch(re.sub(r"/\*.*?\*/", " ", line))
            if found:
                errors.append(
                    f"Dutch in CODE at {src}:{lineno} (tokens: {', '.join(sorted(found))}): "
                    f'"{line.strip()[:80]}" '
                    "-- UI language belongs in the message files, not in a component."
                )
    return errors


def check_models(module_name: str) -> list[str]:
    from pydantic import BaseModel

    module = importlib.import_module(module_name)
    errors: list[str] = []
    seen = False
    for attr_name, obj in vars(module).items():
        if (
            inspect.isclass(obj)
            and issubclass(obj, BaseModel)
            and obj is not BaseModel
            and obj.__module__ == module_name
        ):
            seen = True
            try:
                json_schema = obj.model_json_schema()
            except Exception as exc:  # pragma: no cover - surfaced as a violation
                errors.append(f"{attr_name}: cannot build JSON schema ({exc})")
                continue
            errors.extend(_check_schema(attr_name, json_schema))
            errors.extend(_check_english(attr_name, json_schema))
    if not seen:
        errors.append(f"no Pydantic models defined in {module_name}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Enforce API documentation quality")
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "openapi.snapshot.json",
        help="Path to the OpenAPI snapshot file",
    )
    parser.add_argument(
        "--models",
        type=str,
        default=None,
        help="Validate Pydantic models in this module instead of the snapshot",
    )
    parser.add_argument(
        "--source",
        type=Path,
        nargs="+",
        default=None,
        help="Scan source trees (e.g. app) for non-English text in strings/comments",
    )
    parser.add_argument(
        "--comments-only",
        action="store_true",
        help="With --source: read comments and docstrings only; the code in these trees is data",
    )
    args = parser.parse_args()

    if args.models:
        errors = check_models(args.models)
        scope = args.models
    elif args.source:
        errors = [e for root in args.source for e in check_source(root, comments_only=args.comments_only)]
        scope = f"source tree {' '.join(map(str, args.source))}" + (" (comments)" if args.comments_only else "")
    else:
        errors = check_snapshot(args.snapshot)
        scope = str(args.snapshot)

    if errors:
        print(f"API documentation gate FAILED for {scope} ({len(errors)} issue(s)):")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"API documentation gate passed for {scope}.")
    if args.source:
        print(
            "  NOT COVERED: this cannot verify that a quotation IS a quotation. It checks that the\n"
            "  sentence around it is English -- which is what the rule protects -- not that anyone\n"
            "  ever said the words inside. Dutch prose between quotation marks still passes; the\n"
            "  reviewer is the backstop for that. In test files, and everywhere with --comments-only,\n"
            "  only comments are read (the code carries Dutch DATA on purpose). Markdown, HTML, YAML\n"
            "  and JSON are not read, and the token denylist is a sample of Dutch, not the language."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
