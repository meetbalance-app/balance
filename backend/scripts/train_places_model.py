#!/usr/bin/env python3
"""Train the shipped places model — the long tail of place names as a categoriser (R9 of the ML
report, owner's step of 22 September 2026).

WHAT IT IS FOR. The reader's own model learns from the reader's corrections, and a reader with a
few hundred of them has taught it their exceptions and none of the ordinary shops (measured: 27 %
precise on a fresh sample). The dictionary knows the chains. What neither knows is the long tail —
the bakery, the hairdresser, the parking garage with a name of its own — and that is most of what
a ledger asks the reader about. This model has read 700k such names with their categories, from
the same public place data the fixture comes from, so that a line it has never seen still lands
near the businesses that look like it.

WHAT GOES IN. `export_training_sample.py` in the data project writes one JSON object per line —
name, locality, country, category — for the non-chain merchants of all 31 countries, NL whole and
the rest capped. Chains are left out on purpose: the fixture's n-gram matcher finds them by name,
and a chain the model never saw makes a ledger's dictionary-decided rows a fair calibration set
(`app/services/places_model.py`). Each name becomes a few SYNTHETIC BANK LINES — the shapes Dutch
and other banks actually write: the bare name, name and town, a store number, a card-terminal line
with its PAS number, a CCV/SumUp/Zettle prefix, a legal form — and every line is read through the
app's own `normalize_name`, so the model sees exactly the text the engine will feed it.

WHAT COMES OUT. `backend/data/places_model.pkl`: two hashing vectorizers (word 1-2-grams and
character 3-5-grams, 2^16 buckets each — no vocabulary, so the size is fixed) and a logistic
regression fitted by SGD in chunks, its coefficients in float32. About 13 MB; loaded lazily, the
first time the engine needs it, never at import. The file is tracked like the fixture; the data
behind it is public place data (Overture Maps, Foursquare — `data/NOTICE-places.md`).

Usage:  cd backend && uv run --no-sync python scripts/train_places_model.py <longtail_sample.jsonl.gz>
        [--epochs 2] [--out data/places_model.pkl] [--holdout 0.02] [--seed 20260922]
Runs on two cores in a few minutes; prints the held-out accuracy on synthetic lines (an upper
bound — the gate measures the real one).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import pickle
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.sparse import hstack

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.merchant_lookup import NORMALISER_VERSION, normalize_name  # noqa: E402
from app.services.places_model import (  # noqa: E402
    MODEL_FORMAT,
    N_FEATURES,
    build_vectorizers,
    text_for,
)

CHUNK = 20_000

# The shapes a bank writes a business into. `normalize_name` strips the terminal boilerplate and
# the PAS number, splits letters from digits and drops legal forms; what survives is what the model
# learns from — a name, a town, a store number, the odd rail prefix it must learn to ignore.
_SHAPES = (
    lambda n, loc, i: n,
    lambda n, loc, i: f"{n} {loc}" if loc else n,
    lambda n, loc, i: f"{n.upper()} {loc.upper()}" if loc else n.upper(),
    lambda n, loc, i: f"{n.upper()} {100 + i % 900} {loc.upper()}" if loc else f"{n.upper()} {100 + i % 900}",
    lambda n, loc, i: f"BEA, Betaalpas | {n.upper()} {loc.upper() if loc else ''},PAS{300 + i % 99} | NR:{i:06d}",
    lambda n, loc, i: f"CCV*{n.upper()}",
    lambda n, loc, i: f"SumUp *{n}",
    lambda n, loc, i: f"Zettle_*{n}",
    lambda n, loc, i: f"{n} B.V.",
    lambda n, loc, i: f"{n} {loc} NLD" if loc else f"{n} NLD",
)


def lines_for(name: str, locality: str | None, i: int, rng: random.Random) -> list[str]:
    """Three shapes per name, the bare name always among them."""
    picks = [_SHAPES[0]] + rng.sample(_SHAPES[1:], 2)
    return [text_for(shape(name, locality or "", i), None) for shape in picks]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("sample", help="longtail_sample.jsonl.gz from the data project")
    ap.add_argument("--labels", action="append", default=[],
                    help="a labels .jsonl.gz from the reader run (label_zeker): only its \"zeker\" groups are used, as real bank lines (repeatable)")
    ap.add_argument("--label-weight", type=int, default=3, help="how many times each real, certain line is repeated per epoch")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "places_model.pkl"))
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--holdout", type=float, default=0.02)
    ap.add_argument("--seed", type=int, default=20260922)
    args = ap.parse_args()

    from sklearn.linear_model import SGDClassifier

    rng = random.Random(args.seed)  # noqa: S311 — which synthetic shapes a name takes, not a secret
    rows: list[tuple[str, str | None, str]] = []
    with gzip.open(args.sample, "rt", encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if normalize_name(r["name"]):
                rows.append((r["name"], r.get("locality"), r["category"]))
    rng.shuffle(rows)
    n_hold = int(len(rows) * args.holdout)
    hold, train = rows[:n_hold], rows[n_hold:]

    # THE READER'S CERTAIN LABELS (owner, 22 September 2026): counterparties of a ledger two language-model
    # readers filed independently and both marked "zeker" with the same category — measured 96-99 %
    # in agreement with the owner's own choices. They arrive as the bank wrote them (name and the
    # descriptions seen), so they are the one part of the training set that is REAL bank text; each
    # is repeated `--label-weight` times per epoch. "waarschijnlijk" and "twijfel" never train, and
    # the two measuring sticks were kept out of the reader run altogether.
    real: list[tuple[str, str]] = []   # (text, category)
    for path in args.labels:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                rec = json.loads(line)
                if rec.get("zekerheid") != "zeker" or not str(rec.get("cat", "")).startswith("cat_"):
                    continue
                descs = [e.get("omschrijving") for e in rec.get("voorbeelden", [])] or [None]
                for d in descs:
                    text = text_for(rec["tegenpartij"], d)
                    if text:
                        real.append((text, rec["cat"]))
    classes = sorted({c for _, _, c in rows} | {c for _, c in real})
    print(f"rows {len(rows)} ({len(train)} train, {len(hold)} held out), {len(real)} real certain lines ×{args.label_weight}, {len(classes)} classes")
    print("classes:", Counter(c for _, _, c in rows).most_common())
    if real:
        print("real lines by class:", Counter(c for _, c in real).most_common())

    from sklearn.utils.class_weight import compute_class_weight

    word_vec, char_vec = build_vectorizers()
    class_counts = Counter(c for _, _, c in train)
    # balanced weights, tempered: a class with 73 names would otherwise weigh 1,800 times a class with
    # 131k, and the model would answer it on any stray character; the square root keeps the small
    # classes reachable without letting them shout
    balanced = compute_class_weight("balanced", classes=np.array(classes), y=np.array([c for _, _, c in train] + [c for _, c in real]))
    class_weight = {c: float(np.sqrt(w)) for c, w in zip(classes, balanced, strict=True)}
    clf = SGDClassifier(loss="log_loss", alpha=2e-6, penalty="l2", max_iter=1, tol=None, random_state=args.seed,
                        class_weight=class_weight)

    def featurise(texts: list[str]):
        return hstack([word_vec.transform(texts), char_vec.transform(texts)]).tocsr()

    t0 = time.time()
    seen = 0
    # the real lines are spread over the epoch's chunks so they are never one block at the end
    real_per_chunk = max(1, (len(real) * args.label_weight) // max(1, len(train) // CHUNK)) if real else 0
    for epoch in range(args.epochs):
        rng.shuffle(train)
        real_pool = [pair for pair in real for _ in range(args.label_weight)]
        rng.shuffle(real_pool)
        for start in range(0, len(train), CHUNK):
            chunk = train[start:start + CHUNK]
            texts, labels = [], []
            for i, (name, loc, cat) in enumerate(chunk, start):
                for text in lines_for(name, loc, i, rng):
                    texts.append(text)
                    labels.append(cat)
            for text, cat in real_pool[:real_per_chunk]:
                texts.append(text)
                labels.append(cat)
            real_pool = real_pool[real_per_chunk:]
            X = featurise(texts)
            y = np.array(labels)
            # `class_weight="balanced"` needs the classes on the first call
            clf.partial_fit(X, y, classes=np.array(classes)) if seen == 0 else clf.partial_fit(X, y)
            seen += len(texts)
            if (start // CHUNK) % 10 == 0:
                print(f"  epoch {epoch + 1} chunk {start // CHUNK}: {seen} lines, {time.time() - t0:.0f}s")
    # float32 halves the file; the predictions move in the sixth decimal
    clf.coef_ = clf.coef_.astype(np.float32)
    clf.intercept_ = clf.intercept_.astype(np.float32)

    # held-out synthetic lines: an upper bound on real bank lines
    ok = top = 0
    bands: Counter = Counter()
    for start in range(0, len(hold), CHUNK):
        chunk = hold[start:start + CHUNK]
        texts = [text_for(name, None) for name, _loc, _c in chunk]
        y = [c for _n, _l, c in chunk]
        proba = clf.predict_proba(featurise(texts))
        pred = clf.classes_[proba.argmax(axis=1)]
        conf = proba.max(axis=1)
        ok += int((pred == np.array(y)).sum())
        top += len(y)
        for predicted, confidence, truth in zip(pred, conf, y, strict=True):
            level = int(confidence >= 0.9) + int(confidence >= 0.7) + int(confidence >= 0.5)
            bands[(level, predicted == truth)] += 1
    print(f"held-out (bare names): top-1 {ok / max(top, 1):.3f} over {top}")
    for level, label in ((3, ">=0.90"), (2, "0.70-0.90"), (1, "0.50-0.70"), (0, "<0.50")):
        n = bands[(level, True)] + bands[(level, False)]
        if n:
            print(f"  {label:10} n {n:>6} precision {bands[(level, True)] / n:.3f}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": MODEL_FORMAT,
        "normaliser_version": NORMALISER_VERSION,
        "n_features": N_FEATURES,
        "classes": list(clf.classes_),
        "clf": clf,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "rows": len(rows),
        "real_lines": len(real),
        "epochs": args.epochs,
        "class_counts": dict(class_counts),
    }
    with open(out, "wb") as fh:
        pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"written {out} ({out.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.0f}s")
    # The app loads only the file whose digest `places_model.MODEL_SHA256` names (#1770).
    print(f"sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}: set places_model.MODEL_SHA256 to it to ship this file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
