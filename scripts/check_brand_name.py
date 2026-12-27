#!/usr/bin/env python3
"""No translation may rename the product.

WHAT WENT WRONG (#568). Two Bulgarian strings called the app `Балансът` and `Баланса`; Greek had two
of its own. The file disagreed with itself — 43 Bulgarian strings said `Balance` and 7 said something
else — and every existing gate was green, because a translation that exists and carries the right
placeholders is all they check.

It arrives through the machine translator, and the mistake is a reasonable one: `Balance` is also an
ordinary word. That is exactly why it needs a mechanical answer rather than care.

WHY THIS IS NOT A BAN ON THE WORD. Forty-odd English strings name the product on purpose — the
onboarding, the copilot, the notification subjects. The rule is not "never say Balance"; it is
"where English names the product, every other language must name it the same". That is a comparison
rather than a judgement, and it needs no list of allowed strings.

AND IT ONLY LOOKS MID-SENTENCE, which is the whole reason it can be mechanical. `Balance` is also an
ordinary English noun and most of the time that is what it is: "Balance after", "Balance on {date}",
"Balance is correct" — a bank balance, which SHOULD become `Салдо` in Bulgarian. At the start of a
sentence the capital says nothing, so the two senses are indistinguishable there. Mid-sentence a
capital is not ambiguous: an ordinary noun would be lowercase, so `Balance` there is the product.
A first draft of this check read every capitalised occurrence and reported 200-odd correct
translations as defects.

THE OTHER EXCEPTION: `Balance sheet` is an accounting term rather than the product. German writes
`Bilanz`, Dutch writes `Balansmutatie`, and both are right. Excluded by name, with its reason,
rather than by an allowlist of keys that would go stale.

IT IS A RATCHET, NOT A CLEAN BILL. Translations already rename the product in more than one locale,
across three keys, and they cannot all be repaired in the change that adds this check — the repair is
after-launch (#568) and one of the three is not a brand problem at all. So what fails today is
written down in `brand_name_baseline.txt` and anything beyond it fails here, which is what was asked
for: a new sentence carrying the product name cannot quietly lose it. The list only shrinks — an
entry that no longer fails is an error too, so a repair deletes its line rather than leaving a stale
exemption behind. The count lives in the file and in this check's own output, never in this prose,
because a number written down twice goes wrong in one of the two places.

WHAT THIS CANNOT SEE, said plainly so a green run is not read as more than it is: the product named
at the START of a sentence, where the capital carries no information; a locale that renames it in a
string English does not name it in, since there is nothing to compare against; and the help corpus,
which is English-only and so has no translation to disagree with.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MESSAGES = Path(__file__).resolve().parent.parent / "frontend/src/lib/i18n/messages"
SOURCE = "en"
BASELINE = Path(__file__).resolve().parent / "brand_name_baseline.txt"

# The product name as a standalone capitalised word. `(?!\s+sheet)` is the accounting exception.
BRAND = re.compile(r"\bBalance\b(?!\s+sheet)")
# What ends a sentence, so the capital after it says nothing.
SENTENCE_END = ('.', ':', '!', '?', '"', "'", '\u2014', '\u2022', ')')


def names_the_product(text: str) -> bool:
    """True when `Balance` appears where an ordinary noun would be lowercase."""
    for match in BRAND.finditer(text):
        before = text[: match.start()].rstrip()
        if before and not before.endswith(SENTENCE_END):
            return True
    return False


def flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(flatten(value, path))
        elif isinstance(value, str):
            out[path] = value
    return out


def main() -> int:
    source = flatten(json.loads((MESSAGES / f"{SOURCE}.json").read_text(encoding="utf-8")))
    named = {key: text for key, text in source.items() if names_the_product(text)}
    if not named:
        print("[brand-name] en.json names the product nowhere — nothing to compare", file=sys.stderr)
        return 1

    locales = sorted(
        p.stem for p in MESSAGES.glob("*.json") if p.stem not in {SOURCE, "source-hashes"}
    )
    known = {
        line.strip()
        for line in BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }

    failing: dict[str, str] = {}
    checked = 0
    for locale in locales:
        target = flatten(json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8")))
        for key, source_text in named.items():
            text = target.get(key)
            if text is None:
                continue  # completeness is i18n:check's job, not this one
            checked += 1
            if "Balance" not in text:
                failing[f"{locale}\u00b7{key}"] = f"      en: {source_text}\n      {locale}: {text}"

    fresh = sorted(set(failing) - known)
    repaired = sorted(known - set(failing))

    if fresh:
        print("[brand-name] a translation renamed the product:\n")
        for entry in fresh:
            print(f"  {entry.replace(chr(0xb7), ' · ')}\n{failing[entry]}")
        print(
            "\nThe product is called Balance in every language. Where the English names it"
            " mid-sentence,\nthe translation must name it the same — a reader should not see the app"
            " call itself two\nthings in one interface. Put `Balance` back, or take the name out of"
            " the English sentence,\nwhich is usually the better repair: a clause beside a figure"
            " reads better without it."
        )
        return 1

    if repaired:
        print("[brand-name] the baseline names cases that no longer fail — delete these lines:\n")
        for entry in repaired:
            print(f"  {entry}")
        print(
            "\nA baseline that outlives its defect is an exemption nobody revisits. It only shrinks."
        )
        return 1

    print(
        f"[brand-name] {len(named)} English string(s) name the product mid-sentence; "
        f"{checked - len(failing)} of {checked} translation(s) keep the name"
    )
    if failing:
        print(
            f"  {len(failing)} recorded in {BASELINE.name} and NOT repaired — the repair is #568."
            "\n  One more would fail here; the list only shrinks."
        )
    print(
        "  mid-sentence only: `Balance` is also an ordinary noun, and at the start of a sentence"
        "\n  the capital says nothing — `Balance after` is a bank balance and SHOULD be translated."
        "\n  `Balance sheet` is excluded too: it is the accounting term, not the product."
    )
    print(
        "  NOT COVERED: the product named at the start of a sentence; a locale that renames it"
        "\n  where English does not name it; and the English-only help corpus."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
