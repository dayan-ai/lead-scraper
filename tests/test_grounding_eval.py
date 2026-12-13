"""Keeps the offline grounding evaluation (evals/grounding_eval.py) from regressing."""

from evals.grounding_eval import evaluate, load_cases

# Measured on the committed labelled set (66 synthetic drafts, 37 with a problem); see evals/README.md.
DRAFT_RECALL_FLOOR = 0.86
DRAFT_PRECISION_FLOOR = 0.94


def test_grounding_checker_recall_and_precision_do_not_regress():
    result = evaluate(load_cases())
    assert result["cases"] == 66 and result["positive_cases"] == 37
    assert result["draft_level"]["recall"] >= DRAFT_RECALL_FLOOR
    assert result["draft_level"]["precision"] >= DRAFT_PRECISION_FLOOR
    for flag in ("figure", "url", "email", "phone"):
        assert result["per_flag"][flag]["recall"] == 1.0, flag


def test_labels_only_use_known_flags():
    assert all(case.expected <= {"figure", "url", "email", "phone", "claim"} for case in load_cases())
