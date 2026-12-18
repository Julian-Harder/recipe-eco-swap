"""How well receipt lines are read and matched: our Spanish receipt dictionary vs the ingredient matcher alone.

    python src/evaluate_receipts.py           # dictionary (+ AI matcher for unknown lines) vs AI matcher alone
    python src/evaluate_receipts.py --keyword # same with the keyword matcher (no model download)

Evaluation set: data/eval/receipts/*.txt, three receipts written in the layouts of three Spanish chains
(item and price on one line; weight on the same line; weight on the next line; discounts; tax letters),
labelled by hand in data/eval/receipts/expected.csv. It is small, and the dictionary was written before the
second and third receipts but corrected once after them (sliced turkey breast), so treat the score as optimistic
and add real receipts from testers.
Metric: share of item lines whose food (near duplicates count, see foods.same_food) or non-food label is right.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

from foods import load_foods, same_food  # noqa: E402
from receipts import BRANDS, SIZE, match_items, parse_receipt, plain  # noqa: E402

EVAL = Path(__file__).resolve().parents[1] / "data" / "eval" / "receipts"


def evaluate(matcher, foods, use_dictionary: bool = True) -> dict:
    expected = pd.read_csv(EVAL / "expected.csv", dtype=str, keep_default_na=False)
    found = parsed = right = 0
    for receipt, labels in expected.groupby("receipt"):
        scan = parse_receipt((EVAL / f"{receipt}.txt").read_text(encoding="utf-8"))
        parsed += len(scan.items)
        if use_dictionary:
            items = match_items(scan.items, foods, None, matcher)
            guesses = {plain(i.description): (i.kind, i.food_code) for i in items}
        else:  # baseline: the description, cleaned, straight into the matcher
            guesses = {}
            for item in scan.items:
                query = SIZE.sub(" ", BRANDS.sub(" ", plain(item.description))).lower().strip()
                guesses[plain(item.description)] = ("food", matcher.match_food(query)[0])
        for row in labels.itertuples():
            guess = guesses.get(plain(row.description))
            if guess is None:
                continue
            found += 1
            kind, code = guess
            if row.kind == "nonfood":
                right += kind == "nonfood"
            elif not row.agribalyse_code:  # no Agribalyse food: right if left unmatched
                right += code is None
            else:
                right += kind == "food" and code is not None and same_food(code, row.agribalyse_code, foods)
    return {"lines": len(expected), "parsed": parsed, "found": found, "correct": right, "accuracy": right / len(expected)}


if __name__ == "__main__":
    from match import AIMatcher, KeywordMatcher

    foods = load_foods()
    matcher = KeywordMatcher() if "--keyword" in sys.argv else AIMatcher(foods)
    for label, use in (("Receipt dictionary + matcher", True), (f"{matcher.name} matcher alone", False)):
        r = evaluate(matcher, foods, use)
        print(f"{label:32s} {r['correct']}/{r['lines']} ({r['accuracy']:.0%}) · {r['found']} of {r['lines']} lines read")
