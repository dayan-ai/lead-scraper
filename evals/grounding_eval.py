"""Offline evaluation of the draft grounding checker (``lead_scraper.grounding.check_draft``).

    python -m evals.grounding_eval            # human-readable summary
    python -m evals.grounding_eval --json     # machine-readable

The labelled set (``evals/grounding/labelled_drafts.json``) is hand-written and SYNTHETIC:
no model was called to write or label it. It measures how well the guardrail catches
ungrounded content in drafts -- not how good an LLM's drafts are.

Metrics
  draft level   a draft is "positive" when it has at least one expected flag; the checker
                predicts positive when it returns any flag. Precision, recall and F1.
  per flag      precision and recall for each flag type (figure, url, email, phone, claim).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from lead_scraper.grounding import FLAG_CLAIM, FLAG_EMAIL, FLAG_FIGURE, FLAG_PHONE, FLAG_URL, check_draft
from lead_scraper.models import Lead

DATA_PATH = Path(__file__).parent / "grounding" / "labelled_drafts.json"
EVALUATED_FLAGS = (FLAG_FIGURE, FLAG_URL, FLAG_EMAIL, FLAG_PHONE, FLAG_CLAIM)


@dataclass(frozen=True)
class Case:
    case_id: str
    lead: Lead
    draft: str
    expected: frozenset[str]


@dataclass(frozen=True)
class Score:
    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int

    @property
    def precision(self) -> float:
        flagged = self.true_positives + self.false_positives
        return self.true_positives / flagged if flagged else 1.0

    @property
    def recall(self) -> float:
        relevant = self.true_positives + self.false_negatives
        return self.true_positives / relevant if relevant else 1.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "precision": round(self.precision, 4), "recall": round(self.recall, 4), "f1": round(self.f1, 4)}


def load_cases(path: Path = DATA_PATH) -> list[Case]:
    data = json.loads(path.read_text(encoding="utf-8"))
    leads = {key: Lead(**fields) for key, fields in data["leads"].items()}
    return [Case(item["id"], leads[item["lead"]], item["draft"], frozenset(item["expected_flags"])) for item in data["cases"]]


def _score(pairs: Sequence[tuple[bool, bool]]) -> Score:
    """pairs of (expected, predicted)."""
    return Score(
        true_positives=sum(1 for e, p in pairs if e and p),
        false_positives=sum(1 for e, p in pairs if not e and p),
        false_negatives=sum(1 for e, p in pairs if e and not p),
        true_negatives=sum(1 for e, p in pairs if not e and not p),
    )


def evaluate(cases: Sequence[Case]) -> dict[str, Any]:
    predictions = {case.case_id: frozenset(check_draft(case.draft, case.lead)) for case in cases}
    draft_level = _score([(bool(case.expected), bool(predictions[case.case_id])) for case in cases])
    per_flag = {
        flag: _score([(flag in case.expected, flag in predictions[case.case_id]) for case in cases]).as_dict()
        for flag in EVALUATED_FLAGS
    }
    mistakes = [
        {"id": case.case_id, "draft": case.draft, "expected": sorted(case.expected), "flagged": sorted(predictions[case.case_id])}
        for case in cases
        if case.expected != predictions[case.case_id]
    ]
    return {
        "cases": len(cases),
        "positive_cases": sum(1 for case in cases if case.expected),
        "draft_level": draft_level.as_dict(),
        "per_flag": per_flag,
        "mismatches": mistakes,
    }


def _print_summary(result: dict[str, Any]) -> None:
    level = result["draft_level"]
    print(f"Grounding checker on {result['cases']} synthetic drafts ({result['positive_cases']} with a problem)")
    print(f"draft level: precision {level['precision']:.3f}  recall {level['recall']:.3f}  f1 {level['f1']:.3f}")
    for flag, score in result["per_flag"].items():
        print(f"  {flag:<7} precision {score['precision']:.3f}  recall {score['recall']:.3f}")
    print(f"{len(result['mismatches'])} draft(s) where the flags differ from the labels:")
    for item in result["mismatches"]:
        print(f"  {item['id']}: expected {item['expected']} flagged {item['flagged']} :: {item['draft']}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)
    result = evaluate(load_cases())
    if args.json:
        json.dump(result, sys.stdout, indent=2)
        print()
    else:
        _print_summary(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
