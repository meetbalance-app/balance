"""The landing claims gate, held to the sentences it must and must not catch (#1282).

ADR-0023 lists the words that do not appear as claims in any launch material, among them
end-to-end, ciphertext and encrypted on your device, and allows a negation. The gate is a node
script at the repo root, so these tests drive it through node: import its CLAIMS and ask, per
sentence, whether any pattern fires.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / "scripts" / "check_landing_claims.mjs"

# Importing the gate must not scan: it walks the landing tree and exits only when run as a script.
PROBE = """
const { CLAIMS } = await import(process.env.GATE_URL);
const lines = JSON.parse(process.env.LINES);
console.log(JSON.stringify(lines.map((line) => CLAIMS.some((claim) => claim.re.test(line)))));
"""


def _node() -> str:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return node


# A file's text through the gate's own reader: the line each claim it finds starts on.
FIND = """
const { findClaims } = await import(process.env.GATE_URL);
console.log(JSON.stringify(findClaims(process.env.TEXT).map((found) => found.line)));
"""


def _claim_lines(text: str) -> list[int]:
    env = {**os.environ, "GATE_URL": GATE.as_uri(), "TEXT": text}
    out = subprocess.run(
        [_node(), "--input-type=module", "-e", FIND],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def _flagged(*lines: str) -> list[bool]:
    env = {**os.environ, "GATE_URL": GATE.as_uri(), "LINES": json.dumps(lines)}
    out = subprocess.run(
        [_node(), "--input-type=module", "-e", PROBE],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def test_the_words_adr_0023_bans_are_refused() -> None:
    assert _flagged(
        "Your budget is end-to-end encrypted.",
        "Je budget is end-to-end versleuteld.",
        "Dein Budget ist Ende-zu-Ende verschlüsselt.",
        "A breach hands an attacker nothing but ciphertext.",
    ) == [True, True, True, True]


def test_encrypted_on_your_device_is_refused_in_either_word_order() -> None:
    assert _flagged(
        "Your device encrypts your budget.",
        "Your budget is encrypted on your device before it leaves.",
        "Je budget wordt op je apparaat versleuteld.",
        "Dein Budget wird auf deinem Gerät verschlüsselt.",
    ) == [True, True, True, True]


def test_a_negation_goes_through_because_the_adr_allows_it() -> None:
    assert _flagged(
        "Balance is not end-to-end encrypted, and says so.",
        "Balance is niet end-to-end versleuteld.",
        "Balance ist nicht Ende-zu-Ende verschlüsselt.",
    ) == [False, False, False]


def test_the_landing_sentence_about_the_disk_stays_writable() -> None:
    # The Cloud paragraph says what IS encrypted, on disk. A device pattern that fired on
    # "encrypted on" alone would turn the one honest sentence on the page into a failure.
    assert _flagged(
        "what is encrypted on disk — your two-factor secret, your notification channels",
        "wat versleuteld op schijf staat — je tweestapscode",
        "Was verschlüsselt auf der Platte liegt — dein Zwei-Schritt-Geheimnis",
    ) == [False, False, False]


def test_your_secrets_are_encrypted_is_refused() -> None:
    # #1747: the Dutch founding page said "je geheimen ... zijn versleuteld opgeslagen" while the
    # English and German name the three things that are. The bank key and the copilot API key are
    # secrets too, and they are plain files.
    assert _flagged(
        "je geheimen en de back-up die je downloadt zijn versleuteld opgeslagen",
        "your secrets and the backup you download are stored encrypted",
        "deine Geheimnisse und das Backup, das du herunterlädst, sind verschlüsselt gespeichert",
    ) == [True, True, True]


def test_the_founding_sentence_that_names_the_three_stays_writable() -> None:
    assert _flagged(
        "Wat er daar versleuteld op schijf staat — je tweestapscode, je meldingskanalen en de "
        "back-up die je downloadt — beschermt tegen een gestolen schijf",
        "De bankkey en de copilot-API-sleutel die je meebrengt staan daar als gewone bestanden, "
        "niet versleuteld.",
    ) == [False, False]


def test_a_claim_wrapped_over_two_lines_is_found_where_it_starts() -> None:
    # #1594: read line by line, "encrypted" and "on your device" were two halves, and neither matched.
    assert _claim_lines("<p>\n  Your budget is encrypted\n  on your device before it leaves.\n</p>\n") == [2]


def test_a_blank_line_ends_the_paragraph() -> None:
    # Joined across a blank line, a heading and the text under it would read as one sentence.
    assert _claim_lines("Your device\n\nencrypts nothing on its own.\n") == []


def test_a_negation_on_the_line_above_still_counts() -> None:
    assert _claim_lines("Balance is not\n  end-to-end encrypted, and says so.\n") == []


def test_run_as_a_script_it_still_scans() -> None:
    # The import guard must not swallow the real run: a guard that misread its own path would
    # skip the scan and pass having read nothing. Pass or fail, a scan prints its tag.
    # Run it as CI and the preflight do: a relative path from the repo root.
    out = subprocess.run(
        [_node(), "scripts/check_landing_claims.mjs"],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=GATE.parents[1],
    )
    assert "[landing-claims]" in out.stdout + out.stderr


# #1282 (a), the owner's addendum of 25 September 2026: the categorization section said Balance
# files with machine learning and asks "when confidence is low". It files by itself only the answers
# automatic_filing.py trusts and asks about the rest; the model files nothing.
SAID_UNTIL_1282A = (
    "Balance automatically categorizes your transactions using rules, transaction history and machine learning.",
    "When confidence is low, it asks you.",
    "Balance deelt je transacties vanzelf in, met regels, je transactiegeschiedenis en machine learning.",
    "Is het niet zeker, dan vraagt het jou.",
    "Balance kategorisiert deine Umsätze automatisch — mit Regeln, deinem bisherigen Verlauf und maschinellem Lernen.",
    "Ist es sich nicht sicher, fragt es dich.",
)


def test_machine_learning_as_the_way_balance_files_is_refused() -> None:
    assert _flagged(*SAID_UNTIL_1282A) == [True] * len(SAID_UNTIL_1282A)


def test_how_balance_really_files_stays_writable() -> None:
    sentences = (
        "Balance files a transaction by itself only when it can trust the answer: your own rule, a "
        "correction you made before, or a shop it knows. The rest it asks you about, with its proposal.",
        "Balance deelt een transactie alleen zelf in als het antwoord te vertrouwen is: je eigen regel, "
        "een correctie die je eerder hebt gedaan of een winkel die het kent. De rest legt het aan je voor, "
        "met een voorstel.",
        "Balance ordnet einen Umsatz nur dann selbst zu, wenn die Antwort verlässlich ist: deine eigene "
        "Regel, eine Korrektur, die du schon einmal gemacht hast, oder ein Geschäft, das es kennt. Den "
        "Rest legt es dir mit einem Vorschlag vor.",
        "What Balance cannot file with certainty becomes one question per counterparty — with its "
        "proposal and the reason for it.",
        "Wat Balance niet zeker kan indelen, wordt één vraag per tegenpartij — met een voorstel en de reden erbij.",
        "Was Balance nicht sicher zuordnen kann, wird zu einer Frage pro Zahlungspartner — mit Vorschlag und Begründung.",
    )
    assert _flagged(*sentences) == [False] * len(sentences)
